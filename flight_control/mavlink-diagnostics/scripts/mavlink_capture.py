#!/usr/bin/env python3
import argparse
import json
import math
import struct
import time

import serial

from mavlink_probe import x25_crc


CRC_EXTRA = {
    0: 50,
    1: 124,
    24: 24,
    26: 170,
    29: 115,
    30: 39,
    33: 104,
    36: 222,
    65: 118,
    74: 20,
    77: 143,
    147: 154,
    241: 90,
    253: 83,
}


def next_frame(buffer):
    for start, marker in enumerate(buffer):
        if marker not in (0xFD, 0xFE):
            continue
        if marker == 0xFE:
            if len(buffer) - start < 8:
                return None
            length = buffer[start + 1]
            end = start + 8 + length
            if len(buffer) < end:
                return None
            message_id = buffer[start + 5]
            payload_start = start + 6
            checksum_start = start + 6 + length
            body = buffer[start + 1:payload_start + length]
            system_id = buffer[start + 3]
            component_id = buffer[start + 4]
            protocol = "MAVLink1"
        else:
            if len(buffer) - start < 12:
                return None
            length = buffer[start + 1]
            signature_length = 13 if buffer[start + 2] & 1 else 0
            end = start + 12 + length + signature_length
            if len(buffer) < end:
                return None
            message_id = int.from_bytes(buffer[start + 7:start + 10], "little")
            payload_start = start + 10
            checksum_start = start + 10 + length
            body = buffer[start + 1:payload_start + length]
            system_id = buffer[start + 5]
            component_id = buffer[start + 6]
            protocol = "MAVLink2"
        checksum = int.from_bytes(buffer[checksum_start:checksum_start + 2], "little")
        verified = None
        if message_id in CRC_EXTRA:
            verified = checksum == x25_crc(body + bytes([CRC_EXTRA[message_id]]))
            if not verified:
                del buffer[:start + 1]
                continue
        frame = {
            "message_id": message_id,
            "system_id": system_id,
            "component_id": component_id,
            "payload": buffer[payload_start:payload_start + length],
            "protocol": protocol,
            "verified": verified,
        }
        del buffer[:end]
        return frame
    if len(buffer) > 65536:
        del buffer[:-4096]
    return None


def decode(frame):
    data = frame["payload"]
    message = frame["message_id"]
    result = {"source": [frame["system_id"], frame["component_id"]]}
    if message == 0 and len(data) >= 9:
        result.update(vehicle_type=data[4], autopilot=data[5], base_mode=data[6],
                      system_status=data[7])
    elif message == 1 and len(data) >= 18:
        result.update(load_percent=struct.unpack_from("<H", data, 12)[0] / 10,
                      battery_voltage_v=struct.unpack_from("<H", data, 14)[0] / 1000,
                      battery_current_a=struct.unpack_from("<h", data, 16)[0] / 100,
                      battery_remaining_percent=data[18] if len(data) > 18 else None)
    elif message == 24 and len(data) >= 30:
        result.update(fix_type=data[28], satellites=data[29])
    elif message == 30 and len(data) >= 28:
        values = struct.unpack_from("<6f", data, 4)
        result.update(roll_deg=math.degrees(values[0]), pitch_deg=math.degrees(values[1]),
                      yaw_deg=math.degrees(values[2]), roll_speed_dps=math.degrees(values[3]),
                      pitch_speed_dps=math.degrees(values[4]), yaw_speed_dps=math.degrees(values[5]))
    elif message == 33 and len(data) >= 28:
        result.update(altitude_m=struct.unpack_from("<i", data, 12)[0] / 1000,
                      relative_altitude_m=struct.unpack_from("<i", data, 16)[0] / 1000)
    elif message == 36 and len(data) >= 4:
        channel_count = min(16, (len(data) - 4) // 2)
        channels = list(struct.unpack_from("<" + "H" * channel_count, data, 4))
        channels.extend([None] * (16 - channel_count))
        port_offset = 4 + channel_count * 2
        result.update(port=data[port_offset] if port_offset < len(data) else 0,
                      servo_pwm_us=channels)
    elif message == 65 and len(data) >= 42:
        result.update(channel_count=data[4],
                      channels=list(struct.unpack_from("<8H", data, 5)), rssi=data[41])
    elif message == 74 and len(data) >= 20:
        airspeed, groundspeed, altitude, climb, heading, throttle = struct.unpack_from("<4f hH", data, 0)
        result.update(airspeed_mps=airspeed, groundspeed_mps=groundspeed,
                      altitude_m=altitude, climb_mps=climb, heading_deg=heading,
                      throttle_percent=throttle)
    elif message == 77 and len(data) >= 3:
        result.update(command=int.from_bytes(data[0:2], "little"), result=data[2])
    elif message == 147 and len(data) >= 36:
        result.update(voltages_mv=list(struct.unpack_from("<10H", data, 5)),
                      current_a=struct.unpack_from("<h", data, 25)[0] / 100,
                      consumed_mah=struct.unpack_from("<i", data, 27)[0],
                      remaining_percent=struct.unpack_from("<b", data, 35)[0])
    elif message == 241 and len(data) >= 20:
        result.update(vibration=struct.unpack_from("<3f", data, 8))
    elif message == 253:
        result.update(severity=data[0], text=data[1:].split(b"\x00", 1)[0].decode(errors="replace"))
    elif message in (140, 230, 262, 291, 340, 375):
        result.update(payload_length=len(data), payload_hex=data.hex())
    else:
        return None
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("port")
    parser.add_argument("--baud", type=int, default=921600)
    parser.add_argument("--duration", type=float, default=10.0)
    args = parser.parse_args()
    counts = {}
    latest = {}
    buffer = bytearray()
    bytes_received = 0
    with serial.Serial(args.port, args.baud, timeout=0.05) as connection:
        deadline = time.monotonic() + args.duration
        while time.monotonic() < deadline:
            chunk = connection.read(4096)
            bytes_received += len(chunk)
            buffer.extend(chunk)
            while True:
                frame = next_frame(buffer)
                if frame is None:
                    break
                message = frame["message_id"]
                key = str(message)
                counts[key] = counts.get(key, 0) + 1
                decoded = decode(frame)
                if decoded is not None:
                    decoded["crc_verified"] = frame["verified"]
                    latest[key] = decoded
    print(json.dumps({"port": args.port, "baud": args.baud,
                      "bytes_received": bytes_received,
                      "message_counts": counts, "latest": latest}, indent=2))


if __name__ == "__main__":
    main()
