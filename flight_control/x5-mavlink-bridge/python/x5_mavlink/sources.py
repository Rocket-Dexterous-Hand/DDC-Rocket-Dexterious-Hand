import json
import struct
import threading
import time

import serial

from .protocol import MavlinkParser, make_frame


class SerialFrameSource:
    def __init__(self, port, baud):
        self.connection = serial.Serial(port=port, baudrate=baud, timeout=0.05)
        self.parser = MavlinkParser()

    def frames(self):
        while True:
            data = self.connection.read(4096)
            for frame in self.parser.feed(data):
                yield frame

    def close(self):
        self.connection.close()


class ResilientSerialFrameSource:
    def __init__(self, port, baud, stop_event=None, heartbeat_timeout_s=5,
                 maximum_backoff_s=5):
        self.port = port
        self.baud = baud
        self.stop_event = stop_event or threading.Event()
        self.heartbeat_timeout_s = heartbeat_timeout_s
        self.maximum_backoff_s = maximum_backoff_s
        self.connection = None
        self.parser = None
        self.state = "disconnected"
        self.error = None
        self.reconnects = 0
        self.last_heartbeat_ns = 0
        self.last_frame_ns = 0
        self.connected_since_ns = 0
        self.heartbeat_count = 0
        self.backoff_s = 0.1

    def _log(self, event, **fields):
        print(json.dumps({"event": event, "port": self.port, **fields}), flush=True)

    def _connect(self):
        while not self.stop_event.is_set():
            try:
                self.connection = serial.Serial(self.port, self.baud, timeout=0.05)
                self.parser = MavlinkParser()
                self.state = "connected"
                self.error = None
                self.last_heartbeat_ns = 0
                self.connected_since_ns = time.monotonic_ns()
                self.backoff_s = 0.1
                self._log("serial_connected", baud=self.baud)
                return
            except (serial.SerialException, OSError) as error:
                self.state = "connecting"
                self.error = str(error)
                self._log("serial_connect_failed", error=self.error)
                if self.stop_event.wait(self.backoff_s):
                    return
                self.backoff_s = min(self.maximum_backoff_s, self.backoff_s * 2)

    def _disconnect(self, error):
        if self.connection is not None:
            self.connection.close()
        self.connection = None
        self.parser = None
        self.state = "disconnected"
        self.error = str(error)
        self.reconnects += 1
        self._log("serial_disconnected", error=self.error, reconnects=self.reconnects)

    def frames(self):
        while not self.stop_event.is_set():
            if self.connection is None:
                self._connect()
                if self.connection is None:
                    continue
            try:
                data = self.connection.read(4096)
                for frame in self.parser.feed(data):
                    now = time.monotonic_ns()
                    self.last_frame_ns = now
                    if frame.message_id == 0:
                        self.last_heartbeat_ns = now
                        self.heartbeat_count += 1
                    yield frame
                heartbeat_reference_ns = self.last_heartbeat_ns or self.connected_since_ns
                if (self.heartbeat_timeout_s and
                        time.monotonic_ns() - heartbeat_reference_ns >
                        self.heartbeat_timeout_s * 1e9):
                    raise serial.SerialException("heartbeat timeout")
            except (serial.SerialException, OSError) as error:
                self._disconnect(error)
                if self.stop_event.wait(self.backoff_s):
                    break
                self.backoff_s = min(self.maximum_backoff_s, self.backoff_s * 2)

    def health(self):
        return {
            "state": self.state,
            "error": self.error,
            "reconnects": self.reconnects,
            "heartbeat_count": self.heartbeat_count,
            "last_heartbeat_ns": self.last_heartbeat_ns,
            "last_frame_ns": self.last_frame_ns,
        }

    def close(self):
        self.stop_event.set()
        if self.connection is not None:
            self.connection.close()
            self.connection = None
        self.state = "disconnected"


class SimulatedFrameSource:
    def __init__(self, period_s=0.001):
        self.period_s = period_s
        self.frame_data = self._make_frames()
        self.parser = MavlinkParser()

    @staticmethod
    def _make_frames():
        heartbeat_payload = struct.pack("<IBBBBB", 0, 2, 3, 81, 3, 3)
        attitude_payload = struct.pack("<I6f", 1000, 0.1, -0.2, 0.3, 0.01, 0.02, 0.03)
        servo_payload = struct.pack("<I16HB", 1000, 1000, 1100, 1200, 1300, 1400,
                                    1500, 1600, 1700, 0, 0, 0, 0, 0, 0, 0, 0, 0)
        battery_payload = bytearray(36)
        struct.pack_into("<ii", battery_payload, 0, 100, 0)
        struct.pack_into("<h", battery_payload, 8, 500)
        struct.pack_into("<10H", battery_payload, 10,
                         12000, 0, 0, 0, 0, 0, 0, 0, 0, 0)
        struct.pack_into("<h", battery_payload, 30, 250)
        struct.pack_into("<BBBb", battery_payload, 32, 0, 0, 0, 85)
        return [
            make_frame(0, heartbeat_payload, 0),
            make_frame(30, attitude_payload, 1),
            make_frame(36, servo_payload, 2),
            make_frame(147, battery_payload, 3),
        ]

    def frames(self):
        while True:
            for data in self.frame_data:
                time.sleep(self.period_s)
                for frame in self.parser.feed(data):
                    yield frame

    def close(self):
        pass
