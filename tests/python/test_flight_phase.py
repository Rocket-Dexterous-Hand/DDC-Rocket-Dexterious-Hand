import copy
import os
import struct
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "python"))

from x5_mavlink.flight_phase import FlightPhase, analyze_jsonl, analyze_records
from x5_mavlink.flight_simulation import (
    simulate_hard_landing_records,
    simulate_mission_records,
)
from x5_mavlink.protocol import Frame, decode_frame


class FlightPhaseTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.records = simulate_mission_records()
        cls.result = analyze_records(cls.records)

    def assert_phase_order(self, phases, expected):
        position = 0
        for phase in phases:
            if position < len(expected) and phase == expected[position]:
                position += 1
        self.assertEqual(position, len(expected), phases)

    def test_nominal_flight_segments(self):
        phases = [segment["phase"] for segment in self.result["segments"]]
        self.assert_phase_order(phases, [
            FlightPhase.DISARMED,
            FlightPhase.CLIMB,
            FlightPhase.HOVER,
            FlightPhase.DESCENT,
            FlightPhase.LANDING,
            FlightPhase.TOUCHDOWN_CANDIDATE,
            FlightPhase.LANDED,
            FlightPhase.DISARMED,
        ])
        expected_boundaries = {
            FlightPhase.CLIMB: 4.0,
            FlightPhase.HOVER: 8.0,
            FlightPhase.DESCENT: 13.0,
            FlightPhase.TOUCHDOWN_CANDIDATE: 19.75,
            FlightPhase.LANDED: 21.0,
            FlightPhase.DISARMED: 24.0,
        }
        for phase, expected_time in expected_boundaries.items():
            matches = [segment for segment in self.result["segments"]
                       if segment["phase"] == phase and segment["start_s"] > 3]
            self.assertTrue(matches, phase)
            self.assertAlmostEqual(matches[-1]["start_s"], expected_time, delta=0.25)
        self.assertTrue(self.result["simulated"])
        self.assertEqual(self.result["stats"]["lost"], 0)

    def test_safety_events(self):
        events = self.result["events"]
        armed = [event for event in events if event["type"] == "ARMED"]
        disarmed = [event for event in events if event["type"] == "DISARMED"]
        touchdown = [event for event in events if event["type"] == "TOUCHDOWN_CANDIDATE"]
        on_ground = [event for event in events if event["type"] == "FC_ON_GROUND"]
        disarm_ready = [event for event in events if event["type"] == "DISARM_READY" and event["time_s"] > 10]
        self.assertAlmostEqual(armed[0]["time_s"], 2.0, delta=0.01)
        self.assertAlmostEqual(touchdown[-1]["time_s"], 19.75, delta=0.01)
        self.assertAlmostEqual(on_ground[-1]["time_s"], 21.0, delta=0.01)
        self.assertAlmostEqual(disarm_ready[-1]["time_s"], 22.4, delta=0.01)
        self.assertAlmostEqual(disarmed[-1]["time_s"], 24.0, delta=0.01)
        self.assertGreater(disarm_ready[-1]["time_s"], touchdown[-1]["time_s"])

    def test_hard_landing_is_not_smooth_touchdown(self):
        result = analyze_records(simulate_hard_landing_records())
        self.assertFalse([event for event in result["events"]
                          if event["type"] == "TOUCHDOWN_CANDIDATE" and event["time_s"] > 10])
        self.assertNotIn(FlightPhase.LANDED,
                         [segment["phase"] for segment in result["segments"]])
        self.assertFalse([event for event in result["events"]
                          if event["type"] == "DISARM_READY" and event["time_s"] > 10])

    def test_no_downward_range_means_no_touchdown_candidate(self):
        records = [record for record in self.records if record["message_id"] != 132]
        result = analyze_records(records)
        self.assertFalse([event for event in result["events"]
                          if event["type"] == "TOUCHDOWN_CANDIDATE"])
        self.assertFalse([event for event in result["events"]
                          if event["type"] == "DISARM_READY" and event["time_s"] > 10])

    def test_disarm_requires_flight_controller_on_ground(self):
        records = [record for record in self.records if record["message_id"] != 245]
        result = analyze_records(records)
        self.assertFalse([event for event in result["events"]
                          if event["type"] == "DISARM_READY"])

    def test_descending_near_ground_is_not_touchdown(self):
        result = analyze_records(self.records)
        early = [event for event in result["events"]
                 if event["type"] == "TOUCHDOWN_CANDIDATE" and 17 <= event["time_s"] < 19]
        self.assertEqual(early, [])

    def test_disarm_requires_low_output(self):
        records = copy.deepcopy(self.records)
        for record in records:
            time_s = (record["monotonic_ns"] - 1_000_000_000) / 1e9
            if not 21 <= time_s < 24:
                continue
            if record["message_id"] == 74:
                record["decoded"]["throttle_percent"] = 50
            elif record["message_id"] == 36:
                record["decoded"]["servo_pwm_us"] = [1500] * 16
        result = analyze_records(records)
        self.assertFalse([event for event in result["events"]
                          if event["type"] == "DISARM_READY" and event["time_s"] > 10])

    def test_noise_regression_over_ten_thousand_frames(self):
        records = simulate_mission_records(cycles=8, noise_std=1.0, seed=7)
        self.assertGreater(len(records), 10000)
        result = analyze_records(records)
        self.assertEqual(result["stats"]["malformed"], 0)
        self.assertEqual(result["stats"]["used"], len(records))
        phases = [segment["phase"] for segment in result["segments"]]
        for phase in (FlightPhase.CLIMB, FlightPhase.HOVER, FlightPhase.DESCENT,
                      FlightPhase.LANDING, FlightPhase.LANDED, FlightPhase.DISARMED):
            self.assertGreaterEqual(phases.count(phase), 8, phase)

    def test_loss_duplicate_and_reordering_are_counted(self):
        records = []
        for index, record in enumerate(self.records):
            if index % 100 == 0:
                continue
            records.append(record)
            if index % 137 == 0:
                records.append(copy.deepcopy(record))
        records[100], records[101] = records[101], records[100]
        result = analyze_records(records)
        self.assertGreater(result["stats"]["lost"], 0)
        self.assertGreater(result["stats"]["duplicates"], 0)
        self.assertGreater(result["stats"]["out_of_order"], 0)

    def test_stale_heartbeat_blocks_current_state(self):
        records = [copy.deepcopy(record) for record in self.records
                   if record["monotonic_ns"] <= 5_000_000_000]
        attitude = next(record for record in reversed(records) if record["message_id"] == 30)
        attitude["monotonic_ns"] = 10_000_000_000
        attitude["timestamp_ns"] = 10_000_000_000
        attitude["sequence"] = max(record["sequence"] for record in records) + 2
        records.append(attitude)
        result = analyze_records(records)
        self.assertEqual(result["final"]["phase"], FlightPhase.STALE)
        self.assertFalse(result["final"]["disarm_ready"])

    def test_unverified_frames_are_not_used(self):
        records = copy.deepcopy(self.records[:20])
        for record in records:
            record["decoded"]["crc_verified"] = None
        result = analyze_records(records)
        self.assertEqual(result["stats"]["used"], 0)
        self.assertEqual(result["stats"]["unverified"], len(records))
        self.assertEqual(result["segments"], [])

    def test_real_static_capture_is_disarmed(self):
        path = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
                            "generated", "flight_capture_20261206T211031Z", "telemetry.jsonl")
        if not os.path.exists(path):
            self.skipTest("local flight capture is not present")
        result = analyze_jsonl(path)
        self.assertEqual(result["final"]["phase"], FlightPhase.DISARMED)
        self.assertTrue(set(segment["phase"] for segment in result["segments"]) <=
                        {FlightPhase.UNKNOWN, FlightPhase.DISARMED})
        self.assertFalse([event for event in result["events"] if event["type"] == "ARMED"])

    def test_vertical_speed_conflict_revokes_confirmation(self):
        records = [record for record in copy.deepcopy(self.records)
                   if record["monotonic_ns"] <= 23_500_000_000]
        for record in records:
            time_s = (record["monotonic_ns"] - 1_000_000_000) / 1e9
            if time_s >= 22 and record["message_id"] == 74:
                record["decoded"]["climb_mps"] = 1.0
        result = analyze_records(records)
        self.assertEqual(result["final"]["phase"], FlightPhase.UNKNOWN)
        self.assertTrue(result["final"]["vertical_speed_conflict"])
        self.assertFalse(result["final"]["disarm_ready"])

    def test_wrong_source_is_rejected(self):
        records = copy.deepcopy(self.records[:20])
        for record in records:
            record["decoded"]["source_system"] = 2
        result = analyze_records(records)
        self.assertEqual(result["stats"]["used"], 0)
        self.assertEqual(result["stats"]["source_rejected"], len(records))

    def test_landing_message_decoders(self):
        distance = struct.pack("<IHHHBBBB", 1, 10, 2000, 12, 0, 0, 25, 0)
        decoded = decode_frame(Frame("MAVLink2", 1, 1, 132, distance, True))
        self.assertEqual(decoded["current_distance_m"], 0.12)
        self.assertEqual(decoded["orientation"], 25)
        landed = decode_frame(Frame("MAVLink2", 1, 1, 245, bytes([0, 1]), True))
        self.assertEqual(landed["landed_state"], 1)


if __name__ == "__main__":
    unittest.main()
