import fcntl
import json
import os
import socket
import struct
import time
from collections import deque
from multiprocessing import shared_memory

from .protocol import decode_frame, decode_telemetry, encode_telemetry


class JsonlRecorder:
    def __init__(self, path, flush_interval=1.0):
        self.path = path
        self.flush_interval = flush_interval
        self.file = open(path, "a", buffering=1024 * 1024)
        self.last_flush = time.monotonic()
        self.count = 0

    def record(self, sequence, timestamp_ns, frame):
        value = {
            "sequence": sequence,
            "timestamp_ns": timestamp_ns,
            "recorded_unix_ns": time.time_ns(),
            "message_id": frame.message_id,
            "decoded": decode_frame(frame),
            "payload_hex": frame.payload.hex(),
        }
        self.file.write(json.dumps(value, separators=(",", ":")) + "\n")
        self.count += 1
        now = time.monotonic()
        if now - self.last_flush >= self.flush_interval:
            self.file.flush()
            self.last_flush = now

    def close(self):
        if not self.file.closed:
            self.file.flush()
            self.file.close()


class SharedMemoryLatest:
    HEADER = struct.Struct(">Q q I H B B I")
    MAX_PAYLOAD = 512

    def __init__(self, name, create=False, size=4096):
        if self.HEADER.size + self.MAX_PAYLOAD > size:
            raise ValueError("shared memory is too small")
        self.name = name
        self.owner = create
        self.shm = shared_memory.SharedMemory(name=name, create=create, size=size)

    @classmethod
    def create(cls, name, size=4096):
        try:
            return cls(name, create=True, size=size)
        except FileExistsError:
            instance = cls(name, create=False, size=size)
            instance.owner = True
            instance.shm.buf[:instance.HEADER.size] = b"\x00" * instance.HEADER.size
            return instance

    @classmethod
    def attach(cls, name):
        return cls(name)

    def _read_sequence(self):
        return struct.unpack_from(">Q", self.shm.buf, 0)[0]

    def write(self, sequence, timestamp_ns, frame):
        if len(frame.payload) > self.MAX_PAYLOAD:
            raise ValueError("payload exceeds shared-memory capacity")
        if sequence <= 0 or sequence % 2:
            raise ValueError("distribution sequence must be positive and even")
        start = sequence - 1
        struct.pack_into(">Q", self.shm.buf, 0, start)
        self.HEADER.pack_into(self.shm.buf, 0, sequence, timestamp_ns,
                              frame.message_id, len(frame.payload), frame.system_id,
                              frame.component_id, 0)
        self.shm.buf[self.HEADER.size:self.HEADER.size + len(frame.payload)] = frame.payload
        struct.pack_into(">Q", self.shm.buf, 0, sequence)

    def read(self):
        for _ in range(20):
            sequence = self._read_sequence()
            if sequence == 0 or sequence % 2:
                return None
            raw = bytes(self.shm.buf[:self.HEADER.size + self.MAX_PAYLOAD])
            if self._read_sequence() != sequence:
                continue
            _, timestamp_ns, message_id, payload_len, system_id, component_id, _ = self.HEADER.unpack_from(raw)
            if payload_len > self.MAX_PAYLOAD:
                continue
            payload = raw[self.HEADER.size:self.HEADER.size + payload_len]
            return {
                "sequence": sequence,
                "timestamp_ns": timestamp_ns,
                "message_id": message_id,
                "system_id": system_id,
                "component_id": component_id,
                "payload": payload,
            }
        return None

    def close(self):
        self.shm.close()

    def unlink(self):
        if self.owner:
            try:
                self.shm.unlink()
            except FileNotFoundError:
                pass


class UdpSender:
    def __init__(self, targets):
        self.targets = targets
        self.socket = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)

    def send(self, packet):
        for target in self.targets:
            self.socket.sendto(packet, target)

    def close(self):
        self.socket.close()


class UdpReceiver:
    def __init__(self, host, port):
        self.socket = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.socket.bind((host, port))
        self.socket.settimeout(0.1)

    @property
    def address(self):
        return self.socket.getsockname()

    def receive(self):
        data, _ = self.socket.recvfrom(65535)
        return data, time.monotonic_ns()

    def close(self):
        self.socket.close()


class SerialOwnerLock:
    def __init__(self, path="/tmp/x5-fc-serial.lock"):
        self.file = open(path, "a+")
        try:
            fcntl.flock(self.file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            self.file.close()
            raise

    def close(self):
        if not self.file.closed:
            fcntl.flock(self.file.fileno(), fcntl.LOCK_UN)
            self.file.close()


class TelemetryDistributor:
    def __init__(self, udp_sender=None, shared=None, recorder=None):
        self.udp_sender = udp_sender
        self.shared = shared
        self.recorder = recorder
        self.sequence = 0
        self.published = 0

    def publish(self, frame):
        self.sequence += 2
        timestamp_ns = time.monotonic_ns()
        if self.udp_sender is not None:
            self.udp_sender.send(encode_telemetry(frame, self.sequence, timestamp_ns))
        if self.shared is not None:
            self.shared.write(self.sequence, timestamp_ns, frame)
        if self.recorder is not None:
            self.recorder.record(self.sequence, timestamp_ns, frame)
        self.published += 1
        return self.sequence, timestamp_ns

    def close(self):
        for resource in (self.udp_sender, self.shared, self.recorder):
            if resource is not None:
                resource.close()
        if self.shared is not None:
            self.shared.unlink()


class TelemetryRelay:
    def __init__(self, udp_receiver, shared=None, recorder=None, sequence_window=1024):
        self.udp_receiver = udp_receiver
        self.shared = shared
        self.recorder = recorder
        self.received = 0
        self.lost = 0
        self.duplicates = 0
        self.out_of_order = 0
        self.malformed = 0
        self.highest_sequence = None
        self.shared_sequence = None
        self.recent_sequences = deque()
        self.recent_sequence_set = set()
        self.sequence_window = sequence_window

    def remember(self, sequence):
        self.recent_sequences.append(sequence)
        self.recent_sequence_set.add(sequence)
        while len(self.recent_sequences) > self.sequence_window:
            expired = self.recent_sequences.popleft()
            self.recent_sequence_set.remove(expired)

    def track(self, sequence):
        if sequence in self.recent_sequence_set:
            self.duplicates += 1
            return
        if self.highest_sequence is not None and sequence < self.highest_sequence:
            self.out_of_order += 1
        elif self.highest_sequence is not None:
            self.lost += (sequence - self.highest_sequence) // 2 - 1
        if self.highest_sequence is None or sequence > self.highest_sequence:
            self.highest_sequence = sequence
        self.remember(sequence)

    def receive_once(self):
        try:
            data, _ = self.udp_receiver.receive()
        except TimeoutError:
            return None
        try:
            packet = decode_telemetry(data)
            if packet.sequence <= 0 or packet.sequence % 2:
                raise ValueError("invalid telemetry sequence")
        except ValueError:
            self.malformed += 1
            return None
        self.received += 1
        self.track(packet.sequence)
        if self.recorder is not None:
            self.recorder.record(packet.sequence, packet.timestamp_ns, packet.frame)
        if self.shared is not None and (
                self.shared_sequence is None or packet.sequence > self.shared_sequence):
            self.shared.write(packet.sequence, packet.timestamp_ns, packet.frame)
            self.shared_sequence = packet.sequence
        return packet

    def stats(self):
        return {
            "received": self.received,
            "lost": self.lost,
            "duplicates": self.duplicates,
            "out_of_order": self.out_of_order,
            "malformed": self.malformed,
        }

    def close(self):
        for resource in (self.udp_receiver, self.shared, self.recorder):
            if resource is not None:
                resource.close()
        if self.shared is not None:
            self.shared.unlink()
