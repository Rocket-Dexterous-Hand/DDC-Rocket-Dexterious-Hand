import json
import math
import os
import random
import struct

from .protocol import MavlinkParser, decode_frame, make_frame


MISSION_DURATION_S = 26.0


def mission_state(time_s, hard_landing=False):
    state = {
        "armed": 2 <= time_s < 24,
        "altitude": 0.0,
        "vertical": 0.0,
        "horizontal": 0.0,
        "tilt": 2.0,
        "angular_rate": 1.0,
        "landed_state": 1,
        "throttle": 0,
        "servo_pwm": 1000,
    }
    if 2 <= time_s < 4:
        state.update(landed_state=1)
    elif 4 <= time_s < 8:
        elapsed = time_s - 4
        state.update(altitude=elapsed, vertical=1.0, landed_state=3 if elapsed < 1 else 2,
                     throttle=55, servo_pwm=1600, tilt=5.0, angular_rate=2.0)
    elif 8 <= time_s < 13:
        state.update(altitude=5.0, landed_state=2, throttle=50, servo_pwm=1500,
                     tilt=4.0, angular_rate=2.0)
    elif 13 <= time_s < 17:
        state.update(altitude=5 - (time_s - 13), vertical=-1.0, landed_state=2,
                     throttle=40, servo_pwm=1400, tilt=5.0, angular_rate=2.0)
    elif 17 <= time_s < 20 and hard_landing:
        elapsed = min(time_s - 17, 0.5)
        state.update(altitude=max(0, 1 - 2 * elapsed),
                     vertical=-2.0 if time_s < 17.5 else 0.0,
                     landed_state=4, throttle=20, servo_pwm=1200,
                     tilt=5.0, angular_rate=2.0)
    elif 17 <= time_s < 19:
        state.update(altitude=1 - 0.5 * (time_s - 17), vertical=-0.5,
                     landed_state=4, throttle=20, servo_pwm=1200,
                     tilt=4.0, angular_rate=2.0)
    elif 19 <= time_s < 21:
        state.update(landed_state=4, throttle=0, servo_pwm=1000)
    elif 21 <= time_s < 24:
        state.update(landed_state=1, throttle=0, servo_pwm=1000)
    state["downward_range"] = state["altitude"] + 0.12
    return state


def encode_state(time_s, state):
    milliseconds = int(time_s * 1000) & 0xFFFFFFFF
    base_mode = 81 | (128 if state["armed"] else 0)
    heartbeat = make_frame(0, struct.pack("<IBBBBB", 0, 2, 3, base_mode,
                                         4 if state["armed"] else 3, 3))
    attitude = make_frame(30, struct.pack("<I6f", milliseconds,
                                         math.radians(state["tilt"] / 2),
                                         math.radians(state["tilt"] / 2), 0,
                                         math.radians(state["angular_rate"]),
                                         math.radians(state["angular_rate"] / 2), 0))
    altitude_mm = round(state["altitude"] * 1000)
    global_position = make_frame(33, struct.pack(
        "<Iiiii3hH", milliseconds, 0, 0, altitude_mm, altitude_mm,
        round(state["horizontal"] * 100), 0, round(-state["vertical"] * 100), 0))
    vfr_hud = make_frame(74, struct.pack("<4fhH", 0, state["horizontal"],
                                        state["altitude"], state["vertical"], 0,
                                        state["throttle"]))
    distance_cm = max(0, min(2000, round(state["downward_range"] * 100)))
    distance = make_frame(132, struct.pack("<IHHHBBBB", milliseconds, 10, 2000,
                                          distance_cm, 0, 0, 25, 0))
    extended = make_frame(245, struct.pack("<BB", 0, state["landed_state"]))
    servo = make_frame(36, struct.pack("<I4HB", milliseconds,
                                      *([state["servo_pwm"]] * 4), 0))
    return {
        0: heartbeat,
        30: attitude,
        33: global_position,
        74: vfr_hud,
        132: distance,
        245: extended,
        36: servo,
    }


def simulate_mission_records(cycles=1, rate_hz=20, noise_std=0.0, seed=1,
                             drop_probability=0.0):
    rng = random.Random(seed)
    parser = MavlinkParser()
    records = []
    sequence = 0
    steps = round(MISSION_DURATION_S * rate_hz)
    origin_ns = 1_000_000_000
    for cycle in range(cycles):
        for step in range(steps):
            local_time = step / rate_hz
            time_s = cycle * MISSION_DURATION_S + local_time
            timestamp_ns = origin_ns + round(time_s * 1e9)
            state = mission_state(local_time, hard_landing=False)
            if noise_std:
                state["altitude"] = max(0, state["altitude"] + rng.gauss(0, noise_std * 0.02))
                state["vertical"] += rng.gauss(0, noise_std * 0.05)
                state["downward_range"] = max(0.01, state["downward_range"] + rng.gauss(0, noise_std * 0.01))
                state["tilt"] = max(0, state["tilt"] + rng.gauss(0, noise_std))
                state["angular_rate"] = max(0, state["angular_rate"] + rng.gauss(0, noise_std))
            encoded = encode_state(time_s, state)
            message_ids = [30]
            if step % max(1, rate_hz // 10) == 0:
                message_ids.extend((33, 74, 132))
            if step % max(1, rate_hz // 2) == 0:
                message_ids.extend((245, 36))
            if step % rate_hz == 0:
                message_ids.append(0)
            for message_id in message_ids:
                if drop_probability and rng.random() < drop_probability:
                    continue
                raw = bytearray(encoded[message_id])
                frames = parser.feed(raw)
                for frame in frames:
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
                    })
    return records


def simulate_hard_landing_records(rate_hz=20):
    records = simulate_mission_records(rate_hz=rate_hz)
    for record in records:
        local_time = (record["monotonic_ns"] - 1_000_000_000) / 1e9 % MISSION_DURATION_S
        state = mission_state(local_time, hard_landing=True)
        encoded = encode_state(local_time, state)
        parser = MavlinkParser()
        frames = parser.feed(bytearray(encoded[record["message_id"]]))
        if len(frames) != 1:
            raise RuntimeError("failed to regenerate simulated frame")
        record["decoded"] = decode_frame(frames[0])
        record["payload_hex"] = frames[0].payload.hex()
    return records


def write_simulated_jsonl(path, records):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w") as output:
        for record in records:
            output.write(json.dumps(record, separators=(",", ":")) + "\n")
