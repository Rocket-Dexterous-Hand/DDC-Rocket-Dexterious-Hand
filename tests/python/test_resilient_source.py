import os
import sys
import threading
import unittest
from unittest.mock import patch

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "python"))

import serial
from x5_mavlink.sources import ResilientSerialFrameSource, SimulatedFrameSource


class RecoveringSerial:
    def __init__(self, stop_event):
        self.stop_event = stop_event
        self.read_count = 0

    def read(self, _size):
        self.read_count += 1
        if self.read_count == 1:
            raise serial.SerialException("simulated disconnect")
        self.stop_event.set()
        return SimulatedFrameSource().frame_data[0]

    def close(self):
        pass


class ResilientSourceTests(unittest.TestCase):
    def test_reconnect_after_disconnect(self):
        stop_event = threading.Event()
        recovering = RecoveringSerial(stop_event)
        with patch("x5_mavlink.sources.serial.Serial",
                   side_effect=[serial.SerialException("missing"), recovering, recovering]):
            source = ResilientSerialFrameSource("/dev/fake", 921600, stop_event)
            frames = list(source.frames())
        self.assertEqual(len(frames), 1)
        self.assertEqual(frames[0].message_id, 0)
        self.assertEqual(source.reconnects, 1)
        self.assertEqual(source.health()["state"], "connected")


if __name__ == "__main__":
    unittest.main()
