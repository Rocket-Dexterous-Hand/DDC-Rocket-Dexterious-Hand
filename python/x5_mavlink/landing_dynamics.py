"""Uncalibrated offline MuJoCo vertical landing validation.

The model is not parameter-identified to an S600: hardware_qualified is always
false. Only a simulated scalar collective force is applied to MjData.ctrl; this
module never opens a device or emits a real actuator command. World velocity is
z-up (positive upward), while MAVLink GLOBAL_POSITION_INT.vz is NED (positive
downward). Flight-controller ON_GROUND is delayed telemetry, never physical
contact truth.
"""

import math
from dataclasses import dataclass
from pathlib import Path

import mujoco
import numpy as np

from .flight_phase import analyze_records
from .flight_simulation import encode_state
from .protocol import MavlinkParser, decode_frame


MODEL_PATH = Path(__file__).resolve().parent / "models" / "s600_quad.xml"
ORIGIN_NS = 1_000_000_000
MESSAGE_IDS = (0, 30, 33, 74, 132, 245, 36)
GEAR_NAMES = ("foot_fl", "foot_fr", "foot_rl", "foot_rr")


@dataclass(frozen=True)
class LandingConfig:
    duration_s: float = 22.0
    telemetry_rate_hz: int = 20
    telemetry_delay_s: float = 0.15
    fc_on_ground_hold_s: float = 1.0
    target_altitude_m: float = 1.5
    ascent_start_s: float = 1.0
    ascent_duration_s: float = 4.0
    hover_end_s: float = 9.0
    descent_duration_s: float = 7.0
    final_descent_speed_mps: float = 0.12
    position_gain: float = 32.0
    velocity_gain: float = 11.0
    stable_speed_mps: float = 0.04
    stable_hold_s: float = 1.0
    contact_force_threshold_n: float = 0.05


@dataclass
class LandingResult:
    """Physical samples, simulated MAVLink records, and their separate analyses."""

    summary: dict
    samples: list
    records: list
    analysis: dict

    def report(self):
        report = dict(self.summary)
        report["phases"] = list(dict.fromkeys(
            segment["phase"] for segment in self.analysis["segments"]))
        report["phase_stats"] = dict(self.analysis["stats"])
        report["phase_events"] = list(self.analysis["events"])
        report["validation_passed"] = validation_errors(self) == []
        return report


def _smoothstep(value):
    return value ** 3 * (10 + value * (-15 + 6 * value))


def _smoothstep_derivative(value):
    return 30 * value ** 2 - 60 * value ** 3 + 30 * value ** 4


def _reference(time_s, config):
    ascent_end_s = config.ascent_start_s + config.ascent_duration_s
    descent_end_s = config.hover_end_s + config.descent_duration_s
    if time_s < config.ascent_start_s:
        return 0.0, 0.0
    if time_s < ascent_end_s:
        fraction = (time_s - config.ascent_start_s) / config.ascent_duration_s
        altitude = config.target_altitude_m * _smoothstep(fraction)
        velocity = (config.target_altitude_m * _smoothstep_derivative(fraction) /
                    config.ascent_duration_s)
        return altitude, velocity
    if time_s < config.hover_end_s:
        return config.target_altitude_m, 0.0
    if time_s < descent_end_s:
        fraction = (time_s - config.hover_end_s) / config.descent_duration_s
        altitude = config.target_altitude_m * (1 - _smoothstep(fraction))
        velocity = (-config.target_altitude_m * _smoothstep_derivative(fraction) /
                    config.descent_duration_s)
        return altitude, velocity
    elapsed = time_s - descent_end_s
    return -config.final_descent_speed_mps * elapsed, -config.final_descent_speed_mps


def _ids(model, object_type, name):
    object_id = mujoco.mj_name2id(model, object_type, name)
    if object_id < 0:
        raise ValueError(f"model is missing {name}")
    return object_id


def _contact_force(model, data, ground_id, gear_ids, force):
    total = 0.0
    for index in range(data.ncon):
        contact = data.contact[index]
        pair = {int(contact.geom1), int(contact.geom2)}
        if ground_id not in pair or not pair.intersection(gear_ids):
            continue
        force[:] = 0.0
        mujoco.mj_contactForce(model, data, index, force)
        total += abs(float(force[0]))
    return total


def _sample(time_s, body_height, rest_height, vertical_speed, contact_force,
            thrust, reference_altitude, armed, config):
    return {
        "time_s": time_s,
        "body_height_m": body_height,
        "altitude_m": body_height - rest_height,
        "vertical_speed_z_mps": vertical_speed,
        "vertical_speed_ned_mps": -vertical_speed,
        "horizontal_speed_mps": 0.0,
        "contact_force_n": contact_force,
        "in_contact": contact_force > config.contact_force_threshold_n,
        "collective_thrust_n": thrust,
        "reference_altitude_m": reference_altitude,
        "armed": armed,
    }


def _simulate_physics(config):
    model = mujoco.MjModel.from_xml_path(str(MODEL_PATH))
    data = mujoco.MjData(model)
    mujoco.mj_forward(model, data)
    body_id = _ids(model, mujoco.mjtObj.mjOBJ_BODY, "s600_quad")
    joint_id = _ids(model, mujoco.mjtObj.mjOBJ_JOINT, "vertical_slide")
    ground_id = _ids(model, mujoco.mjtObj.mjOBJ_GEOM, "ground")
    gear_ids = {_ids(model, mujoco.mjtObj.mjOBJ_GEOM, name) for name in GEAR_NAMES}
    rest_height = max(float(-model.geom(name).pos[2] + model.geom(name).size[0])
                      for name in GEAR_NAMES)
    mass_kg = float(model.body_mass[body_id])
    max_thrust = float(model.actuator_ctrlrange[0, 1])
    velocity_index = int(model.jnt_dofadr[joint_id])
    timestep_s = float(model.opt.timestep)
    steps = round(config.duration_s / timestep_s)
    force = np.zeros(6)
    samples = []
    first_contact = None
    stable_landed = None
    airborne = False
    touchdown_idle = False
    stable_since_s = None
    peak_contact_force_n = 0.0
    landing_contact_steps = 0

    initial_force = _contact_force(model, data, ground_id, gear_ids, force)
    samples.append(_sample(0.0, float(data.xpos[body_id, 2]), rest_height,
                           float(data.qvel[velocity_index]), initial_force, 0.0,
                           0.0, False, config))

    for _ in range(steps):
        time_s = float(data.time)
        altitude = float(data.xpos[body_id, 2]) - rest_height
        vertical_speed = float(data.qvel[velocity_index])
        reference_altitude, reference_speed = _reference(time_s, config)
        armed = time_s >= config.ascent_start_s
        thrust = 0.0
        if armed and not touchdown_idle:
            acceleration = (config.position_gain * (reference_altitude - altitude) +
                            config.velocity_gain * (reference_speed - vertical_speed))
            thrust = min(max_thrust, max(0.0, mass_kg * 9.81 + acceleration))
        data.ctrl[0] = thrust
        mujoco.mj_step(model, data)

        time_s = float(data.time)
        vertical_speed = float(data.qvel[velocity_index])
        contact_force = _contact_force(model, data, ground_id, gear_ids, force)
        sample = _sample(time_s, float(data.xpos[body_id, 2]), rest_height,
                         vertical_speed, contact_force, thrust, reference_altitude,
                         time_s >= config.ascent_start_s, config)
        samples.append(sample)
        if sample["altitude_m"] > 0.08 and not sample["in_contact"]:
            airborne = True
        if airborne and first_contact is None and sample["in_contact"]:
            pre_contact_speed = samples[-2]["vertical_speed_z_mps"]
            first_contact = {
                "time_s": time_s,
                "monotonic_ns": ORIGIN_NS + round(time_s * 1e9),
                "impact_speed_mps": max(0.0, -pre_contact_speed),
                "pre_contact_vertical_speed_z_mps": pre_contact_speed,
                "contact_force_n": contact_force,
                "truth_source": "mujoco_contact_force",
            }
            touchdown_idle = True
        if first_contact is not None:
            if sample["in_contact"]:
                landing_contact_steps += 1
                peak_contact_force_n = max(peak_contact_force_n, contact_force)
            if sample["in_contact"] and abs(vertical_speed) <= config.stable_speed_mps:
                if stable_since_s is None:
                    stable_since_s = time_s
                if (stable_landed is None and
                        time_s - stable_since_s >= config.stable_hold_s):
                    stable_landed = {
                        "time_s": time_s,
                        "monotonic_ns": ORIGIN_NS + round(time_s * 1e9),
                        "continuous_contact_s": time_s - stable_since_s,
                        "vertical_speed_z_mps": vertical_speed,
                        "truth_source": "mujoco_contact_and_velocity",
                    }
            else:
                stable_since_s = None

    return model, samples, first_contact, stable_landed, peak_contact_force_n, landing_contact_steps


def _delayed_landed_state(time_s, sample, estimator):
    if (sample["altitude_m"] > 0.05 and not sample["in_contact"]) or \
            (sample["armed"] and sample["vertical_speed_z_mps"] > 0.20):
        estimator["airborne"] = True
    stable_contact = (sample["in_contact"] and
                      abs(sample["vertical_speed_z_mps"]) <= 0.08)
    if stable_contact:
        if estimator["ground_since_s"] is None:
            estimator["ground_since_s"] = time_s
        if not estimator["airborne"]:
            return 1
        if time_s - estimator["ground_since_s"] >= estimator["hold_s"]:
            return 1
        return 4
    estimator["ground_since_s"] = None
    if not estimator["airborne"]:
        return 1
    if sample["vertical_speed_z_mps"] > 0.12:
        return 3
    if sample["vertical_speed_z_mps"] < -0.04 or sample["altitude_m"] < 0.25:
        return 4
    return 2


def _make_records(samples, timestep_s, max_thrust, config):
    parser = MavlinkParser()
    records = []
    sequence = 0
    estimator = {"airborne": False, "ground_since_s": None,
                 "hold_s": config.fc_on_ground_hold_s}
    telemetry_steps = round(config.duration_s * config.telemetry_rate_hz)
    delay_steps = round(config.telemetry_delay_s / timestep_s)
    for step in range(telemetry_steps + 1):
        time_s = step / config.telemetry_rate_hz
        source_index = min(len(samples) - 1, round(time_s / timestep_s))
        delayed = samples[max(0, source_index - delay_steps)]
        landed_state = _delayed_landed_state(time_s, delayed, estimator)
        throttle = round(100 * delayed["collective_thrust_n"] / max_thrust)
        throttle = max(0, min(100, throttle))
        state = {
            "armed": delayed["armed"],
            "altitude": max(0.0, delayed["altitude_m"]),
            "vertical": delayed["vertical_speed_z_mps"],
            "horizontal": 0.0,
            "tilt": 0.0,
            "angular_rate": 0.0,
            "landed_state": landed_state,
            "throttle": throttle,
            "servo_pwm": 1000 + throttle * 10,
            "downward_range": max(0.01, delayed["altitude_m"] + 0.12),
        }
        timestamp_ns = ORIGIN_NS + round(time_s * 1e9)
        encoded = encode_state(time_s, state)
        for message_id in MESSAGE_IDS:
            frames = parser.feed(encoded[message_id])
            if len(frames) != 1 or frames[0].crc_verified is not True:
                raise RuntimeError("failed to create a CRC-valid simulated MAVLink frame")
            frame = frames[0]
            sequence += 2
            records.append({
                "sequence": sequence,
                "monotonic_ns": timestamp_ns,
                "timestamp_ns": timestamp_ns,
                "unix_ns": 1_800_000_000_000_000_000 + timestamp_ns,
                "message_id": frame.message_id,
                "decoded": decode_frame(frame),
                "payload_hex": frame.payload.hex(),
                "simulated": True,
                "source": "mujoco",
                "hardware_qualified": False,
            })
    return records


def validation_errors(result):
    """Return unmet offline functional gates without claiming hardware validation."""

    errors = []
    summary = result.summary
    if summary["first_contact"] is None:
        errors.append("no physical landing contact")
    if summary["stable_landed"] is None:
        errors.append("no sustained physical landing contact")
    phases = {segment["phase"] for segment in result.analysis["segments"]}
    required = {"CLIMB", "HOVER", "DESCENT", "LANDING", "LANDED"}
    if not required.issubset(phases):
        errors.append("missing phases: " + ",".join(sorted(required - phases)))
    disarm_events = [event for event in result.analysis["events"]
                     if event["type"] == "DISARM_READY"]
    if not disarm_events:
        errors.append("no DISARM_READY advisory")
    elif (summary["first_contact"] is not None and
          disarm_events[0]["time_s"] < summary["first_contact"]["time_s"]):
        errors.append("DISARM_READY preceded physical contact")
    if result.analysis["stats"]["unverified"]:
        errors.append("records failed CRC verification")
    return errors


def run_landing_simulation(config=None):
    """Run native MjModel/MjData/mj_step dynamics and delayed MAVLink analysis."""

    config = config or LandingConfig()
    if config.duration_s <= config.hover_end_s + config.descent_duration_s + 2:
        raise ValueError("duration must include time for landing and stabilization")
    if config.telemetry_rate_hz <= 0 or config.telemetry_delay_s < 0:
        raise ValueError("invalid telemetry timing")
    model, samples, first_contact, stable_landed, peak_force, contact_steps = \
        _simulate_physics(config)
    max_thrust = float(model.actuator_ctrlrange[0, 1])
    records = _make_records(samples, float(model.opt.timestep), max_thrust, config)
    analysis = analyze_records(records)
    summary = {
        "simulated": True,
        "source": "mujoco",
        "mujoco_version": mujoco.__version__,
        "uncalibrated": True,
        "hardware_qualified": False,
        "physical_output": False,
        "model": str(MODEL_PATH),
        "timestep_s": float(model.opt.timestep),
        "steps": len(samples) - 1,
        "duration_s": samples[-1]["time_s"],
        "mass_kg": float(model.body_mass[
            _ids(model, mujoco.mjtObj.mjOBJ_BODY, "s600_quad")]),
        "coordinate_convention": "world_z_up_mavlink_ned_vz_down",
        "first_contact": first_contact,
        "stable_landed": stable_landed,
        "impact_speed_mps": first_contact["impact_speed_mps"] if first_contact else None,
        "peak_contact_force_n": peak_force,
        "landing_contact_steps": contact_steps,
        "max_altitude_m": max(sample["altitude_m"] for sample in samples),
        "final_altitude_m": samples[-1]["altitude_m"],
        "telemetry_delay_s": config.telemetry_delay_s,
        "records": len(records),
        "crc_valid_records": sum(record["decoded"]["crc_verified"] is True
                                  for record in records),
    }
    return LandingResult(summary, samples, records, analysis)
