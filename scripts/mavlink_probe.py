#!/usr/bin/env python3
import argparse
import json
import time

import serial


def x25_crc(data):
    crc = 0xFFFF
    for byte in data:
        temporary = (byte ^ (crc & 0xFF)) & 0xFF
        temporary = (temporary ^ ((temporary << 4) & 0xFF)) & 0xFF
        crc = ((crc >> 8) ^ (temporary << 8) ^ (temporary << 3) ^ (temporary >> 4)) & 0xFFFF
    return crc


def heartbeat_from_buffer(buffer):
    for start, marker in enumerate(buffer):
        if marker == 0xFE and len(buffer) - start >= 8:
            payload_length = buffer[start + 1]
            frame_end = start + 8 + payload_length
            if len(buffer) < frame_end:
                continue
            message_id = buffer[start + 5]
            body = buffer[start + 1:start + 6 + payload_length]
            checksum = int.from_bytes(buffer[start + 6 + payload_length:frame_end], "little")
            if message_id == 0 and payload_length == 9 and checksum == x25_crc(body + b"\x32"):
                payload = buffer[start + 6:start + 6 + payload_length]
                return {
                    "protocol": "MAVLink1",
                    "system_id": buffer[start + 3],
                    "component_id": buffer[start + 4],
                    "custom_mode": int.from_bytes(payload[0:4], "little"),
                    "vehicle_type": payload[4],
                    "autopilot": payload[5],
                    "base_mode": payload[6],
                    "system_status": payload[7],
                }
        elif marker == 0xFD and len(buffer) - start >= 12:
            payload_length = buffer[start + 1]
            incompatible_flags = buffer[start + 2]
            signature_length = 13 if incompatible_flags & 1 else 0
            frame_end = start + 12 + payload_length + signature_length
            if len(buffer) < frame_end:
                continue
            message_id = int.from_bytes(buffer[start + 7:start + 10], "little")
            body = buffer[start + 1:start + 10 + payload_length]
            checksum_start = start + 10 + payload_length
            checksum = int.from_bytes(buffer[checksum_start:checksum_start + 2], "little")
            if message_id == 0 and payload_length == 9 and checksum == x25_crc(body + b"\x32"):
                payload = buffer[start + 10:start + 10 + payload_length]
                return {
                    "protocol": "MAVLink2",
                    "system_id": buffer[start + 5],
                    "component_id": buffer[start + 6],
                    "custom_mode": int.from_bytes(payload[0:4], "little"),
                    "vehicle_type": payload[4],
                    "autopilot": payload[5],
                    "base_mode": payload[6],
                    "system_status": payload[7],
                }
    return None


def probe(port, baud, timeout):
    result = {"port": port, "baud": baud, "heartbeats": [], "bytes_received": 0,
              "heartbeat_count": 0}
    try:
        connection = serial.Serial(port=port, baudrate=baud, timeout=0.05)
    except Exception as error:
        result["error"] = str(error)
        return result
    buffer = bytearray()
    started = time.monotonic()
    try:
        while time.monotonic() - started < timeout:
            chunk = connection.read(4096)
            if not chunk:
                continue
            result["bytes_received"] += len(chunk)
            buffer.extend(chunk)
            while True:
                heartbeat = heartbeat_from_buffer(buffer)
                if heartbeat is None:
                    break
                result["heartbeats"].append(heartbeat)
                if len(result["heartbeats"]) > 20:
                    break
            if len(buffer) > 65536:
                del buffer[:-4096]
    finally:
        connection.close()
    result["heartbeat_count"] = len(result["heartbeats"])
    result["heartbeats"] = result["heartbeats"][:3]
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("ports", nargs="+")
    parser.add_argument("--baud", type=int, default=115200)
    parser.add_argument("--timeout", type=float, default=3.0)
    args = parser.parse_args()
    results = [probe(port, args.baud, args.timeout) for port in args.ports]
    print(json.dumps(results, indent=2))
    return 0 if any(result["heartbeat_count"] for result in results) else 2


if __name__ == "__main__":
    raise SystemExit(main())
