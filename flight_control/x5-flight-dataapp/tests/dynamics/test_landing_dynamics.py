import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "python"))

from x5_mavlink.landing_dynamics import ORIGIN_NS, run_landing_simulation, validation_errors


class LandingDynamicsTests(unittest.TestCase):
    """Offline functional tests only; hardware_qualified=false."""

    @classmethod
    def setUpClass(cls):
        cls.result = run_landing_simulation()
        cls.summary = cls.result.summary

    def test_real_mujoco_steps_contact_and_stabilize(self):
        first = self.summary["first_contact"]
        stable = self.summary["stable_landed"]
        self.assertEqual(self.summary["mujoco_version"], "3.8.1")
        self.assertEqual(self.summary["steps"], 22000)
        self.assertGreater(self.summary["max_altitude_m"], 1.4)
        self.assertIsNotNone(first)
        self.assertIsNotNone(stable)
        self.assertGreater(first["time_s"], 9.0)
        self.assertGreater(stable["time_s"], first["time_s"])
        self.assertGreater(self.summary["landing_contact_steps"], 1000)
        self.assertGreater(self.summary["impact_speed_mps"], 0.0)
        self.assertLess(self.summary["impact_speed_mps"], 0.60)
        self.assertGreater(self.summary["peak_contact_force_n"], 13.734)
        self.assertAlmostEqual(self.summary["final_altitude_m"], 0.0, delta=0.005)
        self.assertEqual(first["truth_source"], "mujoco_contact_force")
        self.assertEqual(stable["truth_source"], "mujoco_contact_and_velocity")
        self.assertFalse(self.summary["hardware_qualified"])
        self.assertFalse(self.summary["physical_output"])

    def test_crc_valid_records_produce_slow_landing_phases(self):
        records = self.result.records
        self.assertTrue(records)
        self.assertTrue(all(record["simulated"] for record in records))
        self.assertTrue(all(record["source"] == "mujoco" for record in records))
        self.assertTrue(all(record["decoded"]["crc_verified"] is True
                            for record in records))
        stats = self.result.analysis["stats"]
        self.assertEqual(stats["used"], len(records))
        self.assertEqual(stats["malformed"], 0)
        self.assertEqual(stats["unverified"], 0)
        self.assertEqual(stats["lost"], 0)
        ordered = list(dict.fromkeys(
            segment["phase"] for segment in self.result.analysis["segments"]))
        for phase in ("CLIMB", "HOVER", "DESCENT", "LANDING", "LANDED"):
            self.assertIn(phase, ordered)
        self.assertLess(ordered.index("CLIMB"), ordered.index("HOVER"))
        self.assertLess(ordered.index("HOVER"), ordered.index("DESCENT"))
        self.assertLess(ordered.index("DESCENT"), ordered.index("LANDING"))
        self.assertLess(ordered.index("LANDING"), ordered.index("LANDED"))
        self.assertEqual(validation_errors(self.result), [])

    def test_disarm_advisory_follows_physical_contact_and_delayed_fc_state(self):
        events = self.result.analysis["events"]
        disarm = next(event for event in events if event["type"] == "DISARM_READY")
        fc_on_ground = next(event for event in events if event["type"] == "FC_ON_GROUND")
        first_time = self.summary["first_contact"]["time_s"]
        self.assertGreaterEqual(disarm["time_s"], first_time)
        self.assertGreaterEqual(fc_on_ground["time_s"],
                                first_time + self.summary["telemetry_delay_s"])
        self.assertLess(self.summary["stable_landed"]["time_s"],
                        fc_on_ground["time_s"])
        self.assertTrue(self.result.analysis["final"]["disarm_ready"])
        self.assertTrue(self.result.analysis["final"]["disarm_advisory_only"])

    def test_z_up_and_ned_vertical_signs(self):
        ascent = max(self.result.samples,
                     key=lambda sample: sample["vertical_speed_z_mps"])
        self.assertGreater(ascent["vertical_speed_z_mps"], 0.35)
        self.assertGreater(ascent["body_height_m"], self.result.samples[0]["body_height_m"])
        for sample in self.result.samples[::50]:
            self.assertAlmostEqual(sample["vertical_speed_ned_mps"],
                                   -sample["vertical_speed_z_mps"])
        vfr = next(record for record in self.result.records
                   if record["decoded"]["message"] == "VFR_HUD" and
                   10.0 < (record["monotonic_ns"] - ORIGIN_NS) / 1e9 < 14.0 and
                   record["decoded"]["climb_mps"] < -0.35)
        position = next(record for record in self.result.records
                        if record["monotonic_ns"] == vfr["monotonic_ns"] and
                        record["decoded"]["message"] == "GLOBAL_POSITION_INT")
        self.assertLess(vfr["decoded"]["climb_mps"], 0.0)
        self.assertGreater(position["decoded"]["vz_mps"], 0.0)
        self.assertAlmostEqual(position["decoded"]["vz_mps"],
                               -vfr["decoded"]["climb_mps"], delta=0.011)


if __name__ == "__main__":
    unittest.main()
