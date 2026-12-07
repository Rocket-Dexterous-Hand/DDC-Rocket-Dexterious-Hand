import json
import os
import sys
import tempfile
import unittest
import uuid

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "python"))

from x5_mavlink.benchmark import run_benchmark
from x5_mavlink.distribution import (
    JsonlRecorder,
    SharedMemoryLatest,
    TelemetryDistributor,
    UdpReceiver,
    UdpSender,
)
from x5_mavlink.protocol import decode_telemetry, next_frame
from x5_mavlink.sources import SimulatedFrameSource


class IntegrationTests(unittest.TestCase):
    def test_end_to_end_distribution(self):
        shared = SharedMemoryLatest.create("x5_test_" + uuid.uuid4().hex)
        receiver = UdpReceiver("127.0.0.1", 0)
        with tempfile.TemporaryDirectory() as directory:
            record_path = os.path.join(directory, "capture.jsonl")
            recorder = JsonlRecorder(record_path, flush_interval=0)
            distributor = TelemetryDistributor(
                UdpSender([receiver.address]), shared, recorder)
            source = SimulatedFrameSource()
            try:
                for raw in source.frame_data:
                    distributor.publish(next_frame(bytearray(raw)))
                for _ in range(4):
                    data, _ = receiver.receive()
                    self.assertIsNotNone(decode_telemetry(data))
                latest = shared.read()
                self.assertEqual(latest["sequence"], 8)
                self.assertEqual(distributor.published, 4)
            finally:
                distributor.close()
                receiver.close()
            with open(record_path) as source_file:
                records = [json.loads(line) for line in source_file]
            self.assertEqual(len(records), 4)
            self.assertEqual([record["sequence"] for record in records], [2, 4, 6, 8])

    def test_benchmark(self):
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "bench.json")
            result = run_benchmark(1000, 10000, path)
            self.assertEqual(result["received"], 1000)
            self.assertEqual(result["lost"], 0)
            self.assertEqual(result["sequence_gaps"], 0)
            self.assertEqual(result["duplicates"], 0)
            self.assertFalse(result["hardware_qualified"])
            self.assertGreater(result["latency_us"]["max"], 0)
            self.assertTrue(os.path.isfile(path + ".bin"))


if __name__ == "__main__":
    unittest.main()
