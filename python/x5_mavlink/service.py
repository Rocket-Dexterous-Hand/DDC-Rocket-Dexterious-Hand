import json
import os
import socket
import threading
import time


class ServiceHealth:
    def __init__(self, path, source, distributor, stop_event):
        self.path = path
        self.source = source
        self.distributor = distributor
        self.stop_event = stop_event
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.notify_socket = os.environ.get("NOTIFY_SOCKET")

    def start(self):
        self._notify("READY=1")
        self.thread.start()

    def _notify(self, message):
        if self.notify_socket:
            with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as client:
                client.connect(self.notify_socket)
                client.send(message.encode())

    def _write_health(self):
        payload = getattr(self.source, "health", lambda: {})()
        if not isinstance(payload, dict):
            payload = {}
        payload.update({
            "pid": os.getpid(),
            "published": self.distributor.published,
            "timestamp_ns": time.monotonic_ns(),
        })
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        temporary = self.path + ".tmp"
        with open(temporary, "w") as output:
            json.dump(payload, output)
            output.write("\n")
        os.replace(temporary, self.path)

    def _run(self):
        while not self.stop_event.wait(2):
            try:
                self._write_health()
                self._notify("WATCHDOG=1")
            except (OSError, RuntimeError):
                pass

    def close(self):
        self.stop_event.set()
        self.thread.join(timeout=3)
        try:
            self._notify("STOPPING=1")
        except OSError:
            pass
