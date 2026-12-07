#!/usr/bin/env python3
import argparse
import concurrent.futures
import hmac
import json
import logging
import os
from pathlib import Path
import shlex
import socket
import subprocess
import tempfile
import threading
import time

import paramiko


TEST_USER = "x5dev"
TEST_PASSWORD = "s600-test-only-password"


class ExecServer(paramiko.ServerInterface):
    def __init__(self, project_root):
        self.project_root = project_root

    def get_allowed_auths(self, username):
        return "password"

    def check_auth_password(self, username, password):
        valid = hmac.compare_digest(username, TEST_USER) and hmac.compare_digest(
            password, TEST_PASSWORD
        )
        return paramiko.AUTH_SUCCESSFUL if valid else paramiko.AUTH_FAILED

    def check_channel_request(self, kind, chanid):
        if kind == "session":
            return paramiko.OPEN_SUCCEEDED
        return paramiko.OPEN_FAILED_ADMINISTRATIVELY_PROHIBITED

    def check_channel_exec_request(self, channel, command):
        command = command.decode("utf-8")
        threading.Thread(target=self.execute, args=(channel, command), daemon=True).start()
        return True

    def execute(self, channel, command):
        try:
            result = subprocess.run(
                command,
                shell=True,
                cwd=self.project_root,
                capture_output=True,
                timeout=40,
                env=os.environ.copy(),
            )
            channel.sendall(result.stdout)
            channel.sendall_stderr(result.stderr)
            channel.send_exit_status(result.returncode)
        except Exception as error:
            channel.sendall_stderr(str(error).encode())
            channel.send_exit_status(1)
        finally:
            channel.close()


class PasswordSSHService:
    def __init__(self, project_root):
        self.project_root = project_root
        self.host_key = paramiko.RSAKey.generate(2048)
        self.listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.listener.bind(("127.0.0.1", 0))
        self.listener.listen(32)
        self.listener.settimeout(0.2)
        self.port = self.listener.getsockname()[1]
        self.stopping = threading.Event()
        self.transports = set()
        self.lock = threading.Lock()
        self.thread = threading.Thread(target=self.accept_loop, daemon=True)
        self.thread.start()

    def accept_loop(self):
        while not self.stopping.is_set():
            try:
                connection, _ = self.listener.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            threading.Thread(target=self.start_transport, args=(connection,), daemon=True).start()

    def start_transport(self, connection):
        try:
            transport = paramiko.Transport(connection)
            transport.add_server_key(self.host_key)
            with self.lock:
                self.transports.add(transport)
            transport.start_server(server=ExecServer(self.project_root))
        except (paramiko.SSHException, OSError, EOFError):
            connection.close()

    def stop(self):
        self.stopping.set()
        self.listener.close()
        with self.lock:
            transports = list(self.transports)
        for transport in transports:
            transport.close()
        self.thread.join(timeout=3)


def free_udp_port():
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--server", required=True)
    parser.add_argument("--client", required=True)
    parser.add_argument("--bench", required=True)
    parser.add_argument("--work-dir", required=True)
    args = parser.parse_args()
    source_root = Path(args.server).resolve().parent.parent
    Path(args.work_dir).mkdir(parents=True, exist_ok=True)
    logging.getLogger("paramiko").setLevel(logging.CRITICAL)

    with tempfile.TemporaryDirectory(prefix="ssh-local-", dir=args.work_dir) as temporary:
        root = Path(temporary)
        askpass = root / "askpass.sh"
        askpass.write_text(f"#!/bin/sh\nprintf '%s\\n' '{TEST_PASSWORD}'\n")
        askpass.chmod(0o700)
        wrong_askpass = root / "wrong-askpass.sh"
        wrong_askpass.write_text("#!/bin/sh\nprintf '%s\\n' 'wrong-password'\n")
        wrong_askpass.chmod(0o700)
        ssh_config = root / "ssh_config"
        ssh_config.write_text(
            "Host 127.0.0.1\n"
            "  StrictHostKeyChecking no\n"
            "  UserKnownHostsFile /dev/null\n"
            "  PreferredAuthentications password\n"
            "  PubkeyAuthentication no\n"
            "  NumberOfPasswordPrompts 1\n"
            "  ConnectTimeout 5\n"
            "  LogLevel ERROR\n"
        )
        socket_path = root / "x5-control.sock"
        udp_port = free_udp_port()
        log_path = root / "x5-server.log"
        ssh_service = PasswordSSHService(str(source_root))

        def ssh_run(remote_arguments, password_helper=askpass, timeout=45):
            remote_command = shlex.join([str(item) for item in remote_arguments])
            command = [
                "setsid", "ssh", "-T",
                "-o", "StrictHostKeyChecking=no",
                "-o", "UserKnownHostsFile=/dev/null",
                "-o", "PreferredAuthentications=password",
                "-o", "PubkeyAuthentication=no",
                "-o", "NumberOfPasswordPrompts=1",
                "-o", "ConnectTimeout=5",
                "-o", "LogLevel=ERROR",
                "-p", str(ssh_service.port),
                f"{TEST_USER}@127.0.0.1",
                f"cd {shlex.quote(str(source_root))} && {remote_command}",
            ]
            environment = os.environ.copy()
            environment.update({
                "SSH_ASKPASS": str(password_helper),
                "SSH_ASKPASS_REQUIRE": "force",
                "DISPLAY": "s600-test",
            })
            return subprocess.run(command, capture_output=True, text=True,
                                  timeout=timeout, env=environment)

        common = [args.client, "--socket", str(socket_path),
                  "--udp-port", str(udp_port)]

        def invoke(arguments, expected=0):
            result = ssh_run([*common, *arguments])
            if result.returncode != expected:
                raise AssertionError(
                    f"SSH client {arguments}: expected {expected}, got {result.returncode}\n"
                    f"stdout: {result.stdout}\nstderr: {result.stderr}"
                )
            if not result.stdout.strip():
                return {}
            return json.loads(result.stdout.strip().splitlines()[-1])

        with log_path.open("w") as log:
            server = subprocess.Popen([
                args.server, "--socket", str(socket_path),
                "--udp-port", str(udp_port), "--deadman-ms", "1000",
                "--default-lease-ms", "10000", "--maximum-lease-ms", "10000",
            ], cwd=source_root, stdout=log, stderr=log)
            try:
                deadline = time.monotonic() + 10
                while True:
                    if server.poll() is not None:
                        raise AssertionError(f"local server exited early: {server.returncode}")
                    try:
                        probe = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
                        probe.connect(str(socket_path))
                        probe.close()
                        break
                    except OSError:
                        probe.close()
                        if time.monotonic() >= deadline:
                            raise
                        time.sleep(0.02)

                wrapper_environment = os.environ.copy()
                wrapper_environment.update({
                    "SSH_ASKPASS": str(askpass),
                    "SSH_ASKPASS_REQUIRE": "force",
                    "DISPLAY": "s600-test",
                    "X5_REMOTE_DIR": str(source_root),
                    "X5_SSH_PORT": str(ssh_service.port),
                    "X5_SSH_CONFIG": str(ssh_config),
                })
                wrapped = subprocess.run([
                    "setsid", str(source_root / "scripts" / "x5_client.sh"),
                    f"{TEST_USER}@127.0.0.1", "--socket", str(socket_path),
                    "--udp-port", str(udp_port), "status",
                ], capture_output=True, text=True, timeout=20, env=wrapper_environment)
                assert wrapped.returncode == 0, wrapped.stderr
                assert json.loads(wrapped.stdout.strip().splitlines()[-1])["status"] == "ok"
                assert invoke(["status"])["status"] == "ok"
                shadow_state = root / "shadow.session"
                invoke(["--state", str(shadow_state), "request-shadow", "--lease-ms", "10000"])
                invoke(["--state", str(shadow_state), "send", "--channels", "9,8,7,6", "--wait-echo"])
                assert invoke(["status"])["last_sequence"] == 0

                control_state = root / "control.session"
                control = invoke(["--state", str(control_state), "request-control",
                                  "--lease-ms", "10000"])
                control_id = control["session_id"]
                busy = invoke(["--state", str(root / "second.session"), "request-control"], expected=2)
                assert busy["status"] == "busy"
                invoke(["--state", str(control_state), "arm"])
                invoke(["--state", str(control_state), "send",
                        "--channels", "1,2,3,4", "--wait-echo"])
                status = invoke(["status"])
                assert status["last_sequence"] == 1
                assert status["last_channels"] == [1, 2, 3, 4]
                assert status["active_session_id"] == control_id

                with concurrent.futures.ThreadPoolExecutor(max_workers=4) as executor:
                    statuses = list(executor.map(lambda _: invoke(["status"]), range(4)))
                assert all(item["status"] == "ok" for item in statuses)

                invoke(["estop"])
                invoke(["--state", str(control_state), "send", "--wait-echo",
                        "--timeout-ms", "40"], expected=3)
                assert invoke(["--state", str(control_state), "arm"], expected=2)["status"] == "denied"
                invoke(["clear-estop"])
                assert invoke(["status"])["armed"] == 0
                invoke(["--state", str(control_state), "arm"])
                invoke(["revoke", "--session-id", str(control_id)])
                invoke(["--state", str(control_state), "send", "--wait-echo",
                        "--timeout-ms", "40"], expected=3)
                assert invoke(["status"])["active_session_id"] == 0
                invoke(["--state", str(shadow_state), "release"])

                benchmark_path = root / "ssh-benchmark.json"
                benchmark = ssh_run([
                    args.bench, "--local", "--socket", str(socket_path),
                    "--udp-port", str(udp_port), "--count", "200",
                    "--period-us", "500", "--timeout-ms", "50",
                    "--output", str(benchmark_path),
                ])
                if benchmark.returncode != 0:
                    raise AssertionError(f"SSH benchmark failed: {benchmark.stdout}\n{benchmark.stderr}")
                report = json.loads(benchmark_path.read_text())
                assert report["sent"] == 200 and report["received"] == 200
                assert report["lost"] == 0 and report["passed"] is True
                assert report["hardware_qualified"] is False
                assert report["transport"] == "unix_socket_udp_loopback"
                assert Path(report["raw_samples_file"]).stat().st_size == 1600

                rejected = ssh_run([*common, "status"], password_helper=wrong_askpass)
                assert rejected.returncode != 0
            finally:
                ssh_service.stop()
                server.terminate()
                try:
                    server.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    server.kill()
                    server.wait(timeout=5)
            if server.returncode != 0:
                raise AssertionError(f"local server shutdown returned {server.returncode}")
    print(json.dumps({"status": "ok", "ssh_password_integration": "passed",
                      "benchmark_samples": 200}))


if __name__ == "__main__":
    main()
