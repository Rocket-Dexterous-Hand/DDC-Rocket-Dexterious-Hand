import json
import math
from collections import deque
from dataclasses import asdict, dataclass


class FlightPhase:
    UNKNOWN = "UNKNOWN"
    STALE = "STALE"
    DISARMED = "DISARMED"
    ARMED_GROUND = "ARMED_GROUND"
    CLIMB = "CLIMB"
    HOVER = "HOVER"
    DESCENT = "DESCENT"
    LANDING = "LANDING"
    AIRBORNE_TRANSITION = "AIRBORNE_TRANSITION"
    TOUCHDOWN_CANDIDATE = "TOUCHDOWN_CANDIDATE"
    LANDED = "LANDED"


@dataclass(frozen=True)
class PhaseConfig:
    source_system: int = 1
    source_component: int = 1
    heartbeat_timeout_s: float = 1.5
    motion_timeout_s: float = 0.3
    vertical_conflict_hold_s: float = 0.4
    landed_timeout_s: float = 1.5
    phase_hold_s: float = 0.4
    climb_rate_mps: float = 0.35
    descent_rate_mps: float = 0.35
    hover_vertical_mps: float = 0.25
    hover_horizontal_mps: float = 0.35
    hover_min_altitude_m: float = 0.5
    ground_altitude_m: float = 0.25
    landing_altitude_m: float = 1.0
    contact_range_m: float = 0.18
    contact_release_range_m: float = 0.30
    contact_vertical_mps: float = 0.15
    contact_horizontal_mps: float = 0.20
    contact_tilt_deg: float = 10.0
    contact_angular_rate_dps: float = 8.0
    contact_hold_s: float = 0.75
    contact_range_variation_m: float = 0.05
    max_contact_descent_mps: float = 0.60
    impact_window_s: float = 0.50
    disarm_hold_s: float = 1.0
    disarm_throttle_percent: float = 10.0
    disarm_servo_pwm_us: int = 1100


class FlightPhaseDetector:
    def __init__(self, config=None):
        self.config = config or PhaseConfig()
        self.values = {}
        self.stamps = {}
        self.phase = FlightPhase.UNKNOWN
        self.phase_since_ns = None
        self.candidate_phase = None
        self.candidate_since_ns = None
        self.contact_since_ns = None
        self.contact_range_min = None
        self.contact_range_max = None
        self.contact_rejected = False
        self.disarm_since_ns = None
        self.airborne_context = False
        self.touchdown_evidence = False
        self.climb_history = deque()
        self.last_snapshot = None
        self.vertical_conflict = False
        self.vertical_conflict_since_ns = None
        self.vertical_conflict_active = False

    def put(self, name, timestamp_ns, value):
        if isinstance(value, float) and not math.isfinite(value):
            return
        self.values[name] = value
        self.stamps[name] = timestamp_ns

    def get(self, name, timestamp_ns, timeout_s):
        if name not in self.values:
            return None
        age_s = (timestamp_ns - self.stamps[name]) / 1e9
        if age_s < 0 or age_s > timeout_s:
            return None
        return self.values[name]

    def update(self, timestamp_ns, decoded):
        message = decoded.get("message")
        c = self.config
        if message == "HEARTBEAT" and "armed" in decoded:
            self.put("armed", timestamp_ns, bool(decoded["armed"]))
            self.put("custom_mode", timestamp_ns, decoded.get("custom_mode"))
        elif message == "GLOBAL_POSITION_INT":
            if "relative_altitude_m" in decoded:
                self.put("relative_altitude", timestamp_ns, decoded["relative_altitude_m"])
            if "vz_mps" in decoded:
                self.put("global_vertical_speed", timestamp_ns, -decoded["vz_mps"])
            if "vx_mps" in decoded and "vy_mps" in decoded:
                self.put("global_horizontal_speed", timestamp_ns,
                         math.hypot(decoded["vx_mps"], decoded["vy_mps"]))
        elif message == "VFR_HUD":
            if "climb_mps" in decoded:
                self.put("vfr_vertical_speed", timestamp_ns, decoded["climb_mps"])
            if "groundspeed_mps" in decoded:
                self.put("vfr_horizontal_speed", timestamp_ns, decoded["groundspeed_mps"])
            if "throttle_percent" in decoded:
                self.put("throttle_percent", timestamp_ns, decoded["throttle_percent"])
        elif message == "ATTITUDE":
            if "roll_deg" in decoded and "pitch_deg" in decoded:
                self.put("tilt", timestamp_ns,
                         math.hypot(decoded["roll_deg"], decoded["pitch_deg"]))
            rates = [abs(decoded.get(key, 0)) for key in
                     ("roll_speed_dps", "pitch_speed_dps", "yaw_speed_dps")]
            self.put("angular_rate", timestamp_ns, max(rates))
        elif message == "DISTANCE_SENSOR" and decoded.get("orientation") == 25:
            distance = decoded.get("current_distance_m")
            minimum = decoded.get("min_distance_m", 0)
            maximum = decoded.get("max_distance_m", 0)
            quality = decoded.get("signal_quality")
            valid = (distance is not None and math.isfinite(distance) and
                     distance >= minimum and (maximum <= minimum or distance <= maximum) and
                     quality != 0)
            if valid:
                self.put("downward_range", timestamp_ns, distance)
        elif message == "EXTENDED_SYS_STATE" and "landed_state" in decoded:
            self.put("landed_state", timestamp_ns, decoded["landed_state"])
        elif message == "SERVO_OUTPUT_RAW":
            channels = [value for value in decoded.get("servo_pwm_us", [])
                        if isinstance(value, (int, float)) and value > 0]
            if channels:
                self.put("low_servo_output", timestamp_ns,
                         max(channels) <= c.disarm_servo_pwm_us)

    def motion(self, timestamp_ns):
        c = self.config
        global_vertical = self.get("global_vertical_speed", timestamp_ns, c.motion_timeout_s)
        vfr_vertical = self.get("vfr_vertical_speed", timestamp_ns, c.motion_timeout_s)
        self.vertical_conflict = (global_vertical is not None and vfr_vertical is not None and
                                  abs(global_vertical - vfr_vertical) > 0.30)
        vertical = global_vertical
        if vertical is None:
            vertical = vfr_vertical
        if self.vertical_conflict:
            vertical = None
        horizontal = self.get("global_horizontal_speed", timestamp_ns, c.motion_timeout_s)
        if horizontal is None:
            horizontal = self.get("vfr_horizontal_speed", timestamp_ns, c.motion_timeout_s)
        altitude = self.get("relative_altitude", timestamp_ns, c.motion_timeout_s)
        return vertical, horizontal, altitude

    def low_output(self, timestamp_ns):
        c = self.config
        throttle = self.get("throttle_percent", timestamp_ns, c.motion_timeout_s)
        if throttle is not None:
            return throttle <= c.disarm_throttle_percent
        return self.get("low_servo_output", timestamp_ns, c.motion_timeout_s) is True

    def update_contact(self, timestamp_ns, vertical, horizontal, tilt, angular_rate):
        c = self.config
        distance = self.get("downward_range", timestamp_ns, c.motion_timeout_s)
        if distance is not None and vertical is not None:
            self.climb_history.append((timestamp_ns, vertical))
        while self.climb_history and self.climb_history[0][0] < timestamp_ns - c.impact_window_s * 1e9:
            self.climb_history.popleft()
        if distance is None or distance > c.contact_release_range_m:
            self.contact_since_ns = None
            self.contact_range_min = None
            self.contact_range_max = None
            self.contact_rejected = False
            return False
        stable = (distance <= c.contact_range_m and vertical is not None and
                  horizontal is not None and tilt is not None and angular_rate is not None and
                  abs(vertical) <= c.contact_vertical_mps and
                  horizontal <= c.contact_horizontal_mps and
                  tilt <= c.contact_tilt_deg and angular_rate <= c.contact_angular_rate_dps)
        if not stable:
            self.contact_since_ns = None
            self.contact_range_min = None
            self.contact_range_max = None
            return False
        if self.contact_rejected:
            return False
        if self.contact_since_ns is None:
            if self.climb_history and min(value for _, value in self.climb_history) < -c.max_contact_descent_mps:
                self.contact_rejected = True
                return False
            self.contact_since_ns = timestamp_ns
            self.contact_range_min = distance
            self.contact_range_max = distance
        else:
            self.contact_range_min = min(self.contact_range_min, distance)
            self.contact_range_max = max(self.contact_range_max, distance)
        if self.contact_range_max - self.contact_range_min > c.contact_range_variation_m:
            self.contact_since_ns = timestamp_ns
            self.contact_range_min = distance
            self.contact_range_max = distance
            return False
        return timestamp_ns - self.contact_since_ns >= c.contact_hold_s * 1e9

    def update_disarm(self, timestamp_ns, armed, landed_state, vertical, horizontal,
                      tilt, angular_rate, confirmed_landed):
        stable = (armed is True and landed_state == 1 and confirmed_landed and
                  vertical is not None and
                  horizontal is not None and tilt is not None and angular_rate is not None and
                  abs(vertical) <= self.config.contact_vertical_mps and
                  horizontal <= self.config.contact_horizontal_mps and
                  tilt <= self.config.contact_tilt_deg and
                  angular_rate <= self.config.contact_angular_rate_dps and
                  self.low_output(timestamp_ns))
        if not stable:
            self.disarm_since_ns = None
            return False
        if self.disarm_since_ns is None:
            self.disarm_since_ns = timestamp_ns
        return timestamp_ns - self.disarm_since_ns >= self.config.disarm_hold_s * 1e9

    def raw_phase(self, timestamp_ns, armed, landed_state, contact_candidate,
                  vertical, horizontal, altitude):
        c = self.config
        if armed is None:
            return FlightPhase.STALE if "armed" in self.values else FlightPhase.UNKNOWN
        if not armed:
            return FlightPhase.DISARMED
        if self.vertical_conflict_active:
            return FlightPhase.UNKNOWN
        if landed_state == 1:
            if self.airborne_context and self.touchdown_evidence:
                return FlightPhase.LANDED
            if self.airborne_context:
                return FlightPhase.LANDING
            return FlightPhase.ARMED_GROUND
        if contact_candidate or (self.touchdown_evidence and self.airborne_context):
            return FlightPhase.TOUCHDOWN_CANDIDATE
        if vertical is None or horizontal is None:
            return FlightPhase.AIRBORNE_TRANSITION
        distance = self.get("downward_range", timestamp_ns, c.motion_timeout_s)
        ground_reference = distance if distance is not None else altitude
        near_ground = ground_reference is not None and ground_reference <= c.landing_altitude_m
        on_ground_level = ground_reference is not None and ground_reference <= c.ground_altitude_m
        if vertical > c.climb_rate_mps:
            return FlightPhase.CLIMB
        if vertical < -c.descent_rate_mps:
            return FlightPhase.LANDING if near_ground else FlightPhase.DESCENT
        if (on_ground_level and abs(vertical) <= c.hover_vertical_mps and
                horizontal <= c.hover_horizontal_mps):
            return FlightPhase.ARMED_GROUND
        if (altitude is not None and altitude >= c.hover_min_altitude_m and
                abs(vertical) <= c.hover_vertical_mps and
                horizontal <= c.hover_horizontal_mps):
            return FlightPhase.HOVER
        return FlightPhase.AIRBORNE_TRANSITION

    def update_phase(self, timestamp_ns, raw_phase):
        if self.phase_since_ns is None:
            self.phase_since_ns = timestamp_ns
        if raw_phase == self.phase:
            self.candidate_phase = None
            self.candidate_since_ns = None
            return
        if self.candidate_phase != raw_phase:
            self.candidate_phase = raw_phase
            self.candidate_since_ns = timestamp_ns
        immediate = raw_phase in (FlightPhase.STALE, FlightPhase.DISARMED, FlightPhase.UNKNOWN)
        hold_s = 0 if immediate else self.config.phase_hold_s
        if timestamp_ns - self.candidate_since_ns >= hold_s * 1e9:
            self.phase = raw_phase
            self.phase_since_ns = self.candidate_since_ns
            self.candidate_phase = None
            self.candidate_since_ns = None

    def process(self, timestamp_ns, decoded):
        self.update(timestamp_ns, decoded)
        c = self.config
        armed = self.get("armed", timestamp_ns, c.heartbeat_timeout_s)
        landed_state = self.get("landed_state", timestamp_ns, c.landed_timeout_s)
        vertical, horizontal, altitude = self.motion(timestamp_ns)
        if self.vertical_conflict:
            if self.vertical_conflict_since_ns is None:
                self.vertical_conflict_since_ns = timestamp_ns
            self.vertical_conflict_active = (
                timestamp_ns - self.vertical_conflict_since_ns >= 0.3 * 1e9)
        else:
            self.vertical_conflict_since_ns = None
            self.vertical_conflict_active = False
        tilt = self.get("tilt", timestamp_ns, c.motion_timeout_s)
        angular_rate = self.get("angular_rate", timestamp_ns, c.motion_timeout_s)
        if armed is True and landed_state != 1:
            contact = self.update_contact(timestamp_ns, vertical, horizontal, tilt, angular_rate)
        else:
            contact = False
            self.contact_since_ns = None
            self.contact_range_min = None
            self.contact_range_max = None
            self.contact_rejected = False
            self.climb_history.clear()
        if armed is not True:
            self.airborne_context = False
            self.touchdown_evidence = False
            self.vertical_conflict = False
        else:
            if landed_state in (2, 3, 4) or (altitude is not None and altitude >= c.hover_min_altitude_m):
                self.airborne_context = True
            if contact:
                self.touchdown_evidence = True
            if (altitude is not None and altitude >= c.hover_min_altitude_m and
                    vertical is not None and vertical > c.climb_rate_mps):
                self.touchdown_evidence = False
        raw = self.raw_phase(timestamp_ns, armed, landed_state, contact,
                             vertical, horizontal, altitude)
        self.update_phase(timestamp_ns, raw)
        disarm_ready = self.update_disarm(
            timestamp_ns, armed, landed_state, vertical, horizontal, tilt, angular_rate,
            self.phase == FlightPhase.LANDED and self.touchdown_evidence)
        self.last_snapshot = {
            "timestamp_ns": timestamp_ns,
            "phase": self.phase,
            "raw_phase": raw,
            "phase_since_ns": self.phase_since_ns,
            "armed": armed,
            "landed_state": landed_state,
            "vertical_speed_mps": vertical,
            "horizontal_speed_mps": horizontal,
            "relative_altitude_m": altitude,
            "downward_range_m": self.get("downward_range", timestamp_ns, c.motion_timeout_s),
            "tilt_deg": tilt,
            "angular_rate_dps": angular_rate,
            "touchdown_candidate": contact,
            "contact_rejected_for_impact": self.contact_rejected,
            "vertical_speed_conflict": self.vertical_conflict_active,
            "vertical_speed_mismatch": self.vertical_conflict,
            "disarm_ready": disarm_ready,
            "disarm_advisory_only": True,
        }
        return self.last_snapshot


def new_segment(phase, start_ns):
    return {
        "phase": phase,
        "start_ns": start_ns,
        "end_ns": None,
        "samples": 0,
        "min_relative_altitude_m": None,
        "max_relative_altitude_m": None,
        "min_climb_mps": None,
        "max_climb_mps": None,
        "max_horizontal_speed_mps": None,
    }


def update_segment(segment, snapshot):
    segment["samples"] += 1
    altitude = snapshot["relative_altitude_m"]
    vertical = snapshot["vertical_speed_mps"]
    horizontal = snapshot["horizontal_speed_mps"]
    if altitude is not None:
        for key, function in (("min_relative_altitude_m", min), ("max_relative_altitude_m", max)):
            current = segment[key]
            segment[key] = altitude if current is None else function(current, altitude)
    if vertical is not None:
        for key, function in (("min_climb_mps", min), ("max_climb_mps", max)):
            current = segment[key]
            segment[key] = vertical if current is None else function(current, vertical)
    if horizontal is not None:
        current = segment["max_horizontal_speed_mps"]
        segment["max_horizontal_speed_mps"] = horizontal if current is None else max(current, horizontal)


def analyze_records(records, config=None, require_crc=True):
    detector = FlightPhaseDetector(config)
    segments = []
    current = None
    origin_ns = None
    last_timestamp_ns = None
    last_sequence = None
    stats = {"records": 0, "used": 0, "malformed": 0, "unverified": 0,
             "out_of_order": 0, "duplicates": 0, "lost": 0, "simulated_records": 0,
             "source_rejected": 0}
    events = []
    event_state = {}
    for record in records:
        stats["records"] += 1
        try:
            timestamp_ns = record.get("monotonic_ns", record.get("timestamp_ns"))
            decoded = record["decoded"]
            if timestamp_ns is None:
                raise ValueError("missing timestamp")
        except (KeyError, TypeError, ValueError):
            stats["malformed"] += 1
            continue
        if (decoded.get("source_system") != detector.config.source_system or
                decoded.get("source_component") != detector.config.source_component):
            stats["source_rejected"] += 1
            continue
        if require_crc and decoded.get("crc_verified") is not True:
            stats["unverified"] += 1
            continue
        if last_timestamp_ns is not None and timestamp_ns < last_timestamp_ns:
            stats["out_of_order"] += 1
            continue
        sequence = record.get("sequence")
        if isinstance(sequence, int) and sequence > 0:
            if sequence == last_sequence:
                stats["duplicates"] += 1
                continue
            if last_sequence is not None and sequence < last_sequence:
                stats["out_of_order"] += 1
                continue
            if last_sequence is not None:
                stats["lost"] += max(0, (sequence - last_sequence) // 2 - 1)
            last_sequence = sequence
        if origin_ns is None:
            origin_ns = timestamp_ns
        last_timestamp_ns = timestamp_ns
        stats["used"] += 1
        if record.get("simulated"):
            stats["simulated_records"] += 1
        snapshot = detector.process(timestamp_ns, decoded)
        event_values = {
            "armed": snapshot["armed"],
            "landed_state": snapshot["landed_state"],
            "touchdown_candidate": snapshot["touchdown_candidate"],
            "disarm_ready": snapshot["disarm_ready"],
        }
        for key, value in event_values.items():
            previous = event_state.get(key)
            if value is not None and previous is not None and value != previous:
                event_type = None
                if key == "armed":
                    event_type = "ARMED" if value else "DISARMED"
                elif key == "landed_state" and value == 1:
                    event_type = "FC_ON_GROUND"
                elif key == "touchdown_candidate" and value:
                    event_type = "TOUCHDOWN_CANDIDATE"
                elif key == "disarm_ready" and value:
                    event_type = "DISARM_READY"
                if event_type:
                    events.append({"type": event_type, "timestamp_ns": timestamp_ns,
                                   "time_s": (timestamp_ns - origin_ns) / 1e9})
            event_state[key] = value
        if current is None or snapshot["phase"] != current["phase"]:
            new_start = snapshot["phase_since_ns"]
            if current is not None:
                current["end_ns"] = new_start
            current = new_segment(snapshot["phase"], new_start)
            current["detected_ns"] = timestamp_ns
            segments.append(current)
        current["end_ns"] = timestamp_ns
        update_segment(current, snapshot)
    if current is not None:
        current["end_ns"] = last_timestamp_ns
    output_segments = []
    for segment in segments:
        if len(segments) > 1 and segment["end_ns"] == segment["start_ns"]:
            continue
        item = dict(segment)
        item["start_s"] = (segment["start_ns"] - origin_ns) / 1e9
        item["detected_s"] = (segment["detected_ns"] - origin_ns) / 1e9
        item["end_s"] = (segment["end_ns"] - origin_ns) / 1e9
        item["duration_s"] = max(0, item["end_s"] - item["start_s"])
        output_segments.append(item)
    return {
        "schema_version": 1,
        "config": asdict(detector.config),
        "require_crc": require_crc,
        "stats": stats,
        "simulated": stats["used"] > 0 and stats["simulated_records"] == stats["used"],
        "events": events,
        "segments": output_segments,
        "final": detector.last_snapshot,
        "safety": {
            "physical_output": False,
            "disarm_semantics": "advisory_only_requires_flight_controller_on_ground",
            "power_off_rule": "disarm_and_confirm_propellers_stopped_first",
        },
    }


def analyze_jsonl(path, config=None, require_crc=True):
    def records():
        with open(path) as source:
            for line_number, line in enumerate(source, 1):
                try:
                    yield json.loads(line)
                except json.JSONDecodeError as error:
                    yield {"malformed": True, "line": line_number, "error": str(error)}
    return analyze_records(records(), config, require_crc)
