import json
import os
import sys
import tempfile
import unittest
import uuid
from multiprocessing import shared_memory

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "python"))

from x5_mavlink.distribution import (
    JsonlRecorder,
    SerialOwnerLock,
    SharedMemoryLatest,
    TelemetryDistributor,
    TelemetryRelay,
    UdpReceiver,
    UdpSender,
)
from x5_mavlink.protocol import decode_telemetry, encode_telemetry, next_frame
from x5_mavlink.sources import SimulatedFrameSource


class DistributionTests(unittest.TestCase):
    def test_jsonl_recorder(self):
        frame = next_frame(bytearray(SimulatedFrameSource().frame_data[0]))
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "capture.jsonl")
            recorder = JsonlRecorder(path, flush_interval=0)
            recorder.record(2, 123, frame)
            recorder.close()
            with open(path) as source:
                record = json.loads(source.readline())
            self.assertEqual(record["sequence"], 2)
            self.assertEqual(record["message_id"], 0)
            self.assertEqual(record["payload_hex"], frame.payload.hex())

    def test_shared_memory_latest(self):
        name = "x5_test_" + uuid.uuid4().hex
        shared = SharedMemoryLatest.create(name)
        attached = SharedMemoryLatest.attach(name)
        try:
            frame = next_frame(bytearray(SimulatedFrameSource().frame_data[0]))
            shared.write(2, 456, frame)
            result = attached.read()
            self.assertEqual(result["sequence"], 2)
            self.assertEqual(result["payload"], frame.payload)
        finally:
            attached.close()
            shared.close()
            shared.unlink()

    def test_stale_shared_memory_is_reclaimed(self):
        name = "x5_test_" + uuid.uuid4().hex
        stale = shared_memory.SharedMemory(name=name, create=True, size=4096)
        stale.buf[:8] = b"\xff" * 8
        stale.close()
        shared = SharedMemoryLatest.create(name)
        try:
            self.assertIsNone(shared.read())
        finally:
            shared.close()
            shared.unlink()

    def test_multiple_udp_clients(self):
        first = UdpReceiver("127.0.0.1", 0)
        second = UdpReceiver("127.0.0.1", 0)
        sender = UdpSender([first.address, second.address])
        distributor = TelemetryDistributor(udp_sender=sender)
        frame = next_frame(bytearray(SimulatedFrameSource().frame_data[0]))
        try:
            sequence = distributor.publish(frame)[0]
            for receiver in (first, second):
                data, _ = receiver.receive()
                self.assertEqual(decode_telemetry(data).sequence, sequence)
        finally:
            distributor.close()
            first.close()
            second.close()

    def test_udp_relay_to_shared_memory(self):
        receiver = UdpReceiver("127.0.0.1", 0)
        sender = UdpSender([receiver.address])
        shared = SharedMemoryLatest.create("x5_test_" + uuid.uuid4().hex)
        relay = TelemetryRelay(receiver, shared)
        frame = next_frame(bytearray(SimulatedFrameSource().frame_data[0]))
        try:
            for sequence in (2, 6, 6, 4):
                sender.send(encode_telemetry(frame, sequence, 123456789))
            sender.send(b"bad")
            for _ in range(5):
                relay.receive_once()
            latest = shared.read()
            self.assertEqual(latest["sequence"], 6)
            self.assertEqual(latest["timestamp_ns"], 123456789)
            self.assertEqual(latest["payload"], frame.payload)
            self.assertEqual(relay.stats(), {
                "received": 4,
                "lost": 1,
                "duplicates": 1,
                "out_of_order": 1,
                "malformed": 1,
            })
        finally:
            sender.close()
            relay.close()

    def test_serial_owner_lock(self):
        first = SerialOwnerLock()
        with self.assertRaises(BlockingIOError):
            SerialOwnerLock()
        first.close()
        second = SerialOwnerLock()
        second.close()


if __name__ == "__main__":
    unittest.main()
