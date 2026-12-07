#!/usr/bin/env python3
import argparse
import concurrent.futures
import json
import os
from pathlib import Path
import socket
import ssl
import subprocess
import tempfile
import time


def free_port(sock_type):
    with socket.socket(socket.AF_INET, sock_type) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--server", required=True)
    parser.add_argument("--client", required=True)
    parser.add_argument("--bench", required=True)
    parser.add_argument("--cert-script", required=True)
    parser.add_argument("--acl", required=True)
    parser.add_argument("--work-dir", required=True)
    args = parser.parse_args()

    Path(args.work_dir).mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="integration-", dir=args.work_dir) as temporary:
        root = Path(temporary)
        certs = root / "certs"
        subprocess.run([args.cert_script, str(certs)], check=True, capture_output=True)
        management_port = free_port(socket.SOCK_STREAM)
        udp_port = free_port(socket.SOCK_DGRAM)
        log_path = root / "server.log"
        common = [
            "--certs", str(certs),
            "--management-port", str(management_port),
            "--udp-port", str(udp_port),
        ]

        def invoke(identity, command, state=None, expected=0, extra=None):
            command_line = [args.client, *common, "--identity", identity]
            if state is not None:
                command_line += ["--state", str(state)]
            command_line.append(command)
            if extra:
                command_line += [str(item) for item in extra]
            result = subprocess.run(command_line, capture_output=True, text=True, timeout=10)
            if result.returncode != expected:
                raise AssertionError(
                    f"{identity} {command}: expected {expected}, got {result.returncode}\n"
                    f"stdout: {result.stdout}\nstderr: {result.stderr}"
                )
            if not result.stdout.strip():
                return {}
            return json.loads(result.stdout.strip().splitlines()[-1])

        with log_path.open("w") as log:
            server = subprocess.Popen([
                args.server,
                "--acl", args.acl,
                "--ca", str(certs / "ca.crt"),
                "--cert", str(certs / "server.crt"),
                "--key", str(certs / "server.key"),
                "--management-port", str(management_port),
                "--udp-port", str(udp_port),
                "--deadman-ms", "1000",
                "--default-lease-ms", "1000",
                "--maximum-lease-ms", "10000",
            ], stdout=log, stderr=log)
            try:
                deadline = time.monotonic() + 10
                while True:
                    if server.poll() is not None:
                        raise AssertionError(f"server exited early with {server.returncode}")
                    try:
                        with socket.create_connection(("127.0.0.1", management_port), timeout=0.1):
                            break
                    except OSError:
                        if time.monotonic() >= deadline:
                            raise
                        time.sleep(0.02)

                assert invoke("observer", "status")["status"] == "ok"
                assert invoke("unknown", "status", expected=2)["status"] == "denied"
                assert invoke("observer", "request-control", root / "observer.session", 2)["status"] == "denied"
                assert invoke("observer", "request-shadow", root / "observer.session", 2)["status"] == "denied"
                assert invoke("supervisor", "request-shadow", root / "supervisor.session", 2)["status"] == "denied"
                assert invoke("admin", "request-control", root / "admin.session", 2)["status"] == "denied"
                assert invoke("admin", "estop", expected=2)["status"] == "denied"
                assert invoke("admin", "clear-estop", expected=2)["status"] == "denied"

                shadow_state = root / "developer.session"
                shadow = invoke("developer", "request-shadow", shadow_state,
                                extra=["--lease-ms", "10000"])
                shadow_id = shadow["session_id"]
                invoke("developer", "send", shadow_state,
                       extra=["--channels", "9,8,7,6", "--wait-echo"])
                assert invoke("observer", "status")["last_sequence"] == 0

                controller_state = root / "controller.session"
                control = invoke("controller", "request-control", controller_state,
                                 extra=["--lease-ms", "10000"])
                control_id = control["session_id"]
                assert invoke("controller", "request-control", root / "controller2.session", 2)["status"] == "busy"
                assert invoke("admin", "arm", controller_state, 2)["status"] == "denied"
                invoke("controller", "arm", controller_state)
                invoke("controller", "send", controller_state,
                       extra=["--channels", "1,2,3,4", "--wait-echo"])
                status = invoke("observer", "status")
                assert status["last_sequence"] == 1
                assert status["last_channels"] == [1, 2, 3, 4]
                assert status["active_session_id"] == control_id

                invoke("controller", "send", controller_state, expected=3,
                       extra=["--channels", "1001,0,0,0", "--wait-echo", "--timeout-ms", "40"])
                assert invoke("observer", "status")["last_sequence"] == 1
                invoke("controller", "send", controller_state,
                       extra=["--channels", "4,3,2,1", "--wait-echo"])
                assert invoke("observer", "status")["last_sequence"] == 3
                invoke("developer", "send", shadow_state,
                       extra=["--channels", "5,5,5,5", "--wait-echo"])
                assert invoke("observer", "status")["last_sequence"] == 3

                with concurrent.futures.ThreadPoolExecutor(max_workers=8) as executor:
                    results = list(executor.map(lambda _: invoke("observer", "status"), range(12)))
                assert all(result["status"] == "ok" for result in results)

                with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as malformed:
                    malformed.sendto(bytes(68), ("127.0.0.1", udp_port))
                assert invoke("observer", "status")["status"] == "ok"

                context = ssl.create_default_context(ssl.Purpose.SERVER_AUTH,
                                                     cafile=str(certs / "ca.crt"))
                try:
                    with socket.create_connection(("127.0.0.1", management_port), timeout=2) as raw:
                        with context.wrap_socket(raw, server_hostname="localhost") as tls:
                            tls.sendall(bytes(32))
                            response = tls.recv(96)
                            raise AssertionError(f"mTLS without a client certificate unexpectedly returned {response!r}")
                except (ssl.SSLError, OSError):
                    pass

                assert invoke("supervisor", "revoke",
                              extra=["--session-id", str(control_id)])["status"] == "ok"
                invoke("controller", "send", controller_state, expected=3,
                       extra=["--wait-echo", "--timeout-ms", "40"])
                assert invoke("observer", "status")["active_session_id"] == 0
                assert invoke("controller", "arm", controller_state, 2)["status"] == "not_found"

                replacement = invoke("controller", "request-control", controller_state,
                                     extra=["--lease-ms", "10000"])
                replacement_id = replacement["session_id"]
                assert replacement_id != control_id
                assert replacement["epoch"] > control["epoch"]
                invoke("controller", "arm", controller_state)
                invoke("controller", "send", controller_state,
                       extra=["--channels", "7,7,7,7", "--wait-echo"])
                assert invoke("admin", "revoke",
                              extra=["--session-id", str(replacement_id)])["status"] == "ok"

                deadman = invoke("controller", "request-control", controller_state,
                                 extra=["--lease-ms", "10000"])
                deadman_id = deadman["session_id"]
                invoke("controller", "arm", controller_state)
                invoke("controller", "send", controller_state, extra=["--wait-echo"])
                time.sleep(1.2)
                status = invoke("observer", "status")
                assert status["active_session_id"] == deadman_id
                assert status["armed"] == 0
                assert invoke("controller", "renew", controller_state,
                              extra=["--lease-ms", "10000"])["status"] == "ok"
                assert invoke("observer", "status")["armed"] == 0
                invoke("controller", "send", controller_state, expected=3,
                       extra=["--wait-echo", "--timeout-ms", "40"])
                invoke("controller", "arm", controller_state)
                invoke("controller", "send", controller_state, extra=["--wait-echo"])

                invoke("supervisor", "estop")
                invoke("controller", "send", controller_state, expected=3,
                       extra=["--wait-echo", "--timeout-ms", "40"])
                assert invoke("controller", "arm", controller_state, 2)["status"] == "denied"
                invoke("supervisor", "clear-estop")
                assert invoke("observer", "status")["armed"] == 0
                invoke("controller", "arm", controller_state)
                invoke("controller", "send", controller_state, extra=["--wait-echo"])
                invoke("controller", "release", controller_state)

                assert invoke("admin", "revoke",
                              extra=["--session-id", str(shadow_id)])["status"] == "ok"
                invoke("developer", "send", shadow_state, expected=3,
                       extra=["--wait-echo", "--timeout-ms", "40"])

                benchmark_path = root / "benchmark.json"
                benchmark = subprocess.run([
                    args.bench, *common,
                    "--identity", "controller",
                    "--count", "200",
                    "--period-us", "500",
                    "--timeout-ms", "50",
                    "--output", str(benchmark_path),
                ], capture_output=True, text=True, timeout=30)
                if benchmark.returncode != 0:
                    raise AssertionError(f"benchmark failed: {benchmark.stdout}\n{benchmark.stderr}")
                report = json.loads(benchmark_path.read_text())
                assert report["sent"] == 200
                assert report["received"] == 200
                assert report["lost"] == 0
                assert report["hardware_qualified"] is False
                assert report["passed"] is True
                assert report["rtt_us"]["max"] > 0
                assert Path(report["raw_samples_file"]).stat().st_size == 200 * 8
                assert invoke("observer", "status")["active_session_id"] == 0
            finally:
                server.terminate()
                try:
                    server.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    server.kill()
                    server.wait(timeout=5)
            if server.returncode != 0:
                raise AssertionError(f"server shutdown returned {server.returncode}")
    print(json.dumps({"status": "ok", "integration": "passed", "benchmark_samples": 200}))


if __name__ == "__main__":
    main()
