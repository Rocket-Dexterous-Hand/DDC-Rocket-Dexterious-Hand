# S600 control-link acceptance contract

## Release gates

A release requires three independent gates: code correctness, target performance, and bench safety. A successful shared-runner CI job is not evidence of real-time performance. Physical arming and flight tests are never automatic CI/CD actions.

## Correctness gates

All are blocking:

- The default test path executes the real OpenSSH client with password authentication, runs the client on the simulated X5 host, and exercises Unix Socket management plus loopback UDP.
- A wrong SSH password is rejected; the successful local path requires no application certificate, identity, or ACL arguments.
- SSH carries login and remote commands only, never the real-time UDP stream.
- Valid protocol vectors encode and decode identically across supported clients.
- Malformed lengths, versions, types, integer overflow, invalid HMAC, and out-of-range channels are rejected without output.
- Every role's allowed and denied operations are tested.
- Observer, shadow, unknown, expired, revoked, or unleased sessions produce zero physical output.
- At most one physical control writer exists at any instant.
- Expired and revoked sessions reject 100% of subsequent packets, including delayed old-epoch packets.
- Reconnect does not restore old control authority.
- Replayed or non-increasing sequence numbers do not execute.
- Emergency stop and disarm block output; emergency-stop reset does not implicitly arm.
- Command deadman enters fail-safe within the configured deadman plus measured processing bound.
- Slow or disconnected observers cannot block control.
- Management or client restart cannot create dual ownership or bypass authorization.
- Sanitizers, parser fuzzing, static checks, and warning gates complete without unresolved high-severity findings.

The critical invariants are more important than a global coverage percentage:

```text
no valid lease or not armed -> no physical output
revoked or expired lease -> no physical output
emergency stop or deadman -> configured safe state
any number of connected clients -> at most one physical writer
```

## CI/CD stages

Pull requests run builds, protocol golden tests, role and lease state tests, integration tests, static/warning checks, sanitizer tests, and short parser fuzzing where supported.

Main-branch integration adds malformed traffic, multi-client contention, revocation, reconnect, timeout, and fault-injection tests. Network impairment can be introduced with netem on an isolated test interface or namespace.

Target-attached nightly jobs run fixed-hardware benchmarks, maximum-client tests, telemetry load, CPU/network background load, and fail-safe tests. Release candidates additionally require a 24-hour hardware-in-the-loop soak. Deployment artifacts include source and configuration hashes and support rollback. Real arming requires separate human approval.

## Benchmark definitions and reporting

Freeze packet size, rate, client counts, link topology, build flags, authentication settings, CPU/IRQ affinity, kernel, power mode, and test duration before comparing runs.

Report:

- `L_net`, `L_ctrl`, and RTT as applicable, each with P50, P99, P99.9, P99.99, and maximum.
- Sent, received, lost, duplicated, reordered, malformed, rejected, and deadline-missed counts.
- Packet size, offered rate, throughput, and bandwidth.
- CPU per core, memory trend, temperature, and throttling on target hardware.
- Control ownership transitions, revocation propagation, and fail-safe activation time.
- Clock synchronization method and measured uncertainty for one-way results.

For a soft 200 microsecond target, use `P99.99 < 200 us` unless a stricter contract is chosen. For a hard deadline, require `max < 200 us` and zero deadline misses throughout the defined qualification matrix. Finite testing cannot prove an unbounded worst case.

Use enough samples for tail claims; target at least ten million packets for P99.99 qualification and repeat independent runs. Every required run must pass. Do not select the best run or delete timeout/loss samples. Local loopback benchmarks are functional regression evidence only and must set `hardware_qualified: false`.

## Required target test matrix

1. One controller with no other clients.
2. One controller with maximum observers.
3. One controller with maximum shadow clients.
4. Full telemetry load during control.
5. Production HMAC, mTLS, audit, and logging configuration.
6. CPU, memory, and network background load.
7. Disconnection, preemption, revocation, and management restart.
8. Packet delay, jitter, loss, duplication, and reordering injection.
9. Thermal and 24-hour stability testing.

Any unauthorized output, dual writer, stale-lease execution, fail-safe failure, crash, deadlock, or sanitizer error rejects the release regardless of latency.

## Evidence package

Each target report must include hardware models, NICs, link speed and topology, OS/kernel, PREEMPT_RT configuration, CPU/IRQ settings, binary/configuration hashes, authentication switches, packet profile, sample count, run duration, clock uncertainty, raw latency histogram, and all deadline-miss records. Do not run synchronous per-packet logging or heavy packet capture during measured runs.
