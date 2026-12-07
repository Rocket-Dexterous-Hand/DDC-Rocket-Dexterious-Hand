# S600 Control Link — C++

`v0.1.0` — C++20 multi-client control-link prototype for THOR/RDK X5 development.

The historical `s600` name refers to the control-link project, not the flight-controller hardware. The physical flight controller used during development was a Matek H743 running ArduPilot.

## Scope

- Unix Socket management plus authenticated loopback UDP after SSH login.
- Optional mTLS remote mode with role-based access control.
- One exclusive control lease, concurrent shadow sessions, renewal, revocation, emergency stop, and command deadman handling.
- Four signed 16-bit command channels, HMAC-SHA-256 authentication, and replay rejection.
- C++ and process-level integration tests, including a real OpenSSH client against a local test server.
- **Simulated actuator output only.** This package does not drive a flight controller, motor, servo, or gripper.

The X5/MAVLink telemetry bridge and hardware diagnostic tools are distributed separately.

## Requirements

- Linux with C++20 compiler and CMake 3.20 or later.
- OpenSSL development files.
- Python 3, Paramiko, and an OpenSSH client for integration tests.

Ubuntu 24.04:

```bash
sudo apt-get update
sudo apt-get install -y cmake g++ libssl-dev openssl python3 python3-paramiko openssh-client
```

## Build and test

```bash
cmake -S . -B build -DCMAKE_BUILD_TYPE=Release
cmake --build build -j2
ctest --test-dir build --output-on-failure
```

Run the local simulated control benchmark:

```bash
./scripts/run_local_benchmark.sh build 10000 1000 generated/benchmark.json
```

Loopback latency is functional regression evidence only. It does not qualify wireless, cross-machine, flight-controller, or actuator latency. See `docs/acceptance.md` for the hardware qualification contract.

## Simulated local run

Terminal 1:

```bash
./build/s600_server --local --udp-port 9444 --deadman-ms 500
```

Terminal 2:

```bash
./build/s600_client --local --udp-port 9444 --state /tmp/s600-demo.session request-control
./build/s600_client --local --udp-port 9444 --state /tmp/s600-demo.session status
```

`arm`, `disarm`, `send`, and `estop` affect the simulated state machine only. They do not constitute an aircraft safety interlock.

## Release contents

Only source code, test code, configuration examples, documentation, and CI definitions are included. Build directories, generated certificates, private keys, session files, local dependencies, captured flight data, and benchmark output are excluded. No license was present in the original project; this package does not add one.
