# S600 control-link architecture

## Objective and latency boundary

The link connects THOR and other development clients to an S600 control gateway. The desired control latency is below 200 microseconds (0.2 ms), but the exact percentile, packet profile, and measurement points must be frozen before hardware acceptance.

Recommended hardware definition:

- `t0`: immediately before the THOR send system call.
- `t1`: immediately after the S600 UDP receive system call.
- `t2`: after authentication, lease arbitration, range checks, and completion of the write to the flight-controller interface.
- `L_net = t1 - t0`.
- `L_ctrl = t2 - t0`.
- RTT is measured using one client clock and never divided by two to claim one-way latency.

`L_ctrl` excludes subsequent flight-controller processing and physical servo motion. Cross-machine one-way measurements require documented clock synchronization and uncertainty, preferably hardware PTP timestamps.

## Trust and process boundaries

```text
Developer computer / THOR
  |-- SSH password login and remote command only
                         |
                         v
                   RDK X5 sshd
                         |
  Unix Socket management + authenticated loopback UDP
                         |
                  local lease arbiter
                         |
              simulated output in local v1
                         |
              later: sole S600 real-time writer
                         |
               flight controller / servos
```

The default development mode uses SSH for login only. It does not send the real-time stream through SSH/TCP. After login, the client runs on X5 and connects to the local server through a Unix Socket and loopback UDP. No application certificate, tenant identity, or ACL assignment is required.

The local Unix Socket uses `SO_PEERCRED` only to associate session ownership with the operating-system UID. This is not an application role assignment. Users sharing one SSH account share that identity and can affect one another's sessions. Any local development user may request shadow/control sessions and issue revocation or emergency-stop commands; global control remains exclusive.

The legacy fixed binary protocol over mTLS remains available for remote-mode compatibility and regression testing. The management plane may use gRPC in a later production iteration, but it must not add work to the real-time path.

The real-time path must not perform disk I/O, database lookups, certificate verification, synchronous logging, or blocking management calls. Use precomputed session state and in-memory validation. Telemetry and slow clients must not block control traffic.

S600 exclusively owns physical output. A direct THOR USB control path to the same flight controller is a second writer and must be disabled or made read-only before physical deployment.

## Identities and roles

In the default X5 SSH mode, SSH authenticates the login and no application tenant identity is assigned. The operating-system UID is used only as session ownership metadata. A shared SSH account cannot provide per-person attribution.

In the optional mTLS remote mode, every person and device has a unique certificate. Certificate CN identifies the identity and is mapped to a role by the S600 ACL.

- Observer: status and telemetry only.
- Developer: observer rights plus shadow sessions; never physical output.
- Controller: observer and shadow rights plus control lease, arm, and control commands.
- Supervisor: observer rights plus revocation, emergency stop, and simulated emergency-stop reset; no implicit control right.
- Administrator: session inspection and revocation; no implicit physical control or emergency-stop reset right.

Connection permission, control permission, and arming are independent. Production arming requires a separate local physical safety interlock. The local simulated reset/arm operations are not acceptable as the final aircraft safety mechanism.

## Sessions, leases, and epochs

A session contains identity, role, kind, random session ID, random 256-bit UDP authentication key, epoch, expiration, and replay state.

- Control sessions require the controller role and are globally exclusive for the first version.
- Developer and controller roles may hold shadow sessions concurrently.
- Leases have bounded durations and are renewed over management connections.
- Expiration uses the S600 monotonic clock only.
- Revocation deactivates the session and advances the global epoch; delayed packets from old sessions must fail.
- Reconnecting never restores an old lease.
- A shorter command deadman interval disarms output if valid commands stop. Lease renewal does not re-arm automatically.
- Lease duration and deadman timeout are separate settings.

The UDP packet authenticates the fixed header and payload with HMAC-SHA-256 truncated to 128 bits. Verification uses a constant-time comparison. Sequence numbers are strictly increasing in the first version. Client timestamps are informational and never determine authorization or expiration.

## Output states and priority

Highest priority first:

1. Hardware emergency stop and flight-controller fail-safe.
2. S600 emergency stop, range enforcement, and deadman protection.
3. Supervisor revocation.
4. Valid active control lease while explicitly armed.
5. Shadow commands, recorded but never sent to physical output.
6. Observers.

Loss of commands enters a configured vehicle-safe behavior. It must not blindly zero all PWM channels. The local sink only simulates `apply`, `shadow`, and `failsafe` transitions.

## Local first-version boundary

The local implementation provides:

- C++20, POSIX sockets, and OpenSSL for optional remote-mode compatibility.
- Default X5 SSH password workflow with actual OpenSSH client integration tests.
- Certificate-free local management over a Unix Socket plus authenticated loopback UDP.
- Legacy mTLS management and certificate-CN ACL mapping for remote-mode regression coverage.
- Concurrent local shadow sessions and one global exclusive control session.
- Lease request, renewal, release, revocation, arm/disarm, emergency stop, and status.
- Authenticated fixed-size UDP commands with replay rejection and channel bounds.
- Simulated actuator output and deadman fail-safe.
- C++ client CLI, protocol/state tests, process-level mTLS integration tests, and RTT benchmark output.
- No physical actuator access and no claim of target-hardware latency compliance.

Later hardware work must add the S600 actuator adapter, local safety interlock, hardware timestamping, PTP validation, RT scheduling, IRQ/CPU affinity, load testing, and the complete target benchmark matrix.
