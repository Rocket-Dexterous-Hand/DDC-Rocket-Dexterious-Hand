import os
import struct
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "python"))

from x5_mavlink.protocol import (
    MavlinkParser,
    decode_frame,
    decode_telemetry,
    encode_telemetry,
    next_frame,
)
from x5_mavlink.sources import SimulatedFrameSource


class ProtocolTests(unittest.TestCase):
    def test_heartbeat_roundtrip(self):
        data = SimulatedFrameSource().frame_data[0]
        parser = MavlinkParser()
        frames = parser.feed(data)
        self.assertEqual(len(frames), 1)
        self.assertEqual(frames[0].message_id, 0)
        decoded = decode_frame(frames[0])
        self.assertEqual(decoded["vehicle_type"], 2)
        self.assertEqual(decoded["autopilot"], 3)
        self.assertEqual(decoded["base_mode"], 81)
        self.assertTrue(decoded["crc_verified"])

    def test_fragmented_input(self):
        data = SimulatedFrameSource().frame_data[0]
        parser = MavlinkParser()
        frames = []
        for byte in data:
            frames.extend(parser.feed(bytes([byte])))
        self.assertEqual(len(frames), 1)

    def test_bad_crc_resynchronizes(self):
        data = SimulatedFrameSource().frame_data[0]
        corrupted = data[:-1] + bytes([data[-1] ^ 1])
        parser = MavlinkParser()
        frames = parser.feed(b"\x00\xff" + corrupted + data)
        self.assertEqual(len(frames), 1)
        self.assertEqual(parser.crc_invalid, 1)
        self.assertEqual(parser.crc_valid, 1)

    def test_udp_golden_vector(self):
        frame = next_frame(bytearray(SimulatedFrameSource().frame_data[0]))
        data = encode_telemetry(frame, 2, 123456789)
        self.assertEqual(data[:4], b"X5T1")
        self.assertEqual(len(data), 32 + len(frame.payload))
        packet = decode_telemetry(data)
        self.assertEqual(packet.sequence, 2)
        self.assertEqual(packet.timestamp_ns, 123456789)
        self.assertEqual(packet.frame.payload, frame.payload)
        with self.assertRaises(ValueError):
            decode_telemetry(data[:31])

    def test_servo_decode(self):
        frame = next_frame(bytearray(SimulatedFrameSource().frame_data[2]))
        decoded = decode_frame(frame)
        self.assertEqual(decoded["message"], "SERVO_OUTPUT_RAW")
        self.assertEqual(decoded["servo_pwm_us"][:4], [1000, 1100, 1200, 1300])

    def test_truncated_servo_decode(self):
        payload = bytes.fromhex("0aad4c2ce803e803e803e803")
        from x5_mavlink.protocol import Frame
        decoded = decode_frame(Frame("MAVLink2", 1, 1, 36, payload, True))
        self.assertEqual(decoded["servo_pwm_us"][:4], [1000, 1000, 1000, 1000])
        self.assertEqual(decoded["port"], 0)

    def test_battery_decode(self):
        frame = next_frame(bytearray(SimulatedFrameSource().frame_data[3]))
        decoded = decode_frame(frame)
        self.assertEqual(decoded["message"], "BATTERY_STATUS")
        self.assertEqual(decoded["voltages_mv"][0], 12000)
        self.assertEqual(decoded["current_a"], 2.5)
        self.assertEqual(decoded["consumed_mah"], 100)
        self.assertEqual(decoded["temperature_c"], 5.0)
        self.assertEqual(decoded["remaining_percent"], 85)

    def test_rc_channels_decode(self):
        payload = bytearray(42)
        struct.pack_into("<18H", payload, 4, *range(1000, 1018))
        payload[40] = 18
        payload[41] = 200
        from x5_mavlink.protocol import Frame
        decoded = decode_frame(Frame("MAVLink2", 1, 1, 65, payload, True))
        self.assertEqual(decoded["channel_count"], 18)
        self.assertEqual(decoded["channels"], list(range(1000, 1018)))
        self.assertEqual(decoded["rssi"], 200)

    def test_truncated_vfr_hud_decode(self):
        payload = bytes.fromhex("000000007ac68d3b0ad7233cf70d3b3cfd")
        from x5_mavlink.protocol import Frame
        decoded = decode_frame(Frame("MAVLink2", 1, 1, 74, payload, True))
        self.assertEqual(decoded["airspeed_mps"], 0)
        self.assertAlmostEqual(decoded["groundspeed_mps"], 0.0043266388)
        self.assertNotIn("throttle_percent", decoded)


if __name__ == "__main__":
    unittest.main()
