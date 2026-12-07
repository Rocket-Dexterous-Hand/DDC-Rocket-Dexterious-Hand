import argparse
import json
import os
import signal
import threading
import time

from .benchmark import run_benchmark
from .flight_phase import analyze_jsonl, analyze_records
from .flight_simulation import simulate_mission_records, write_simulated_jsonl
from .distribution import (
    JsonlRecorder,
    SerialOwnerLock,
    SharedMemoryLatest,
    TelemetryDistributor,
    TelemetryRelay,
    UdpReceiver,
    UdpSender,
)
from .protocol import decode_frame, decode_telemetry
from .service import ServiceHealth
from .sources import ResilientSerialFrameSource, SimulatedFrameSource


def run_bridge(args):
    if not args.simulate and not args.port:
        raise ValueError("--port is required unless --simulate is used")
    lock = SerialOwnerLock()
    shared = None if args.no_shm else SharedMemoryLatest.create(args.shm_name)
    udp = UdpSender([(args.udp_host, args.udp_port)])
    recorder = None
    if args.record:
        os.makedirs(os.path.dirname(os.path.abspath(args.record)), exist_ok=True)
        recorder = JsonlRecorder(args.record)
    stop_event = threading.Event()

    def request_stop(_signum, _frame):
        stop_event.set()

    signal.signal(signal.SIGINT, request_stop)
    signal.signal(signal.SIGTERM, request_stop)
    source = (SimulatedFrameSource() if args.simulate else
              ResilientSerialFrameSource(args.port, args.baud, stop_event,
                                         args.heartbeat_timeout))
    distributor = TelemetryDistributor(udp, shared, recorder)
    health = ServiceHealth("/run/x5-fc-bridge/health.json", source, distributor, stop_event)
    health.start()
    started = time.monotonic()
    try:
        for frame in source.frames():
            distributor.publish(frame)
            if args.duration and time.monotonic() - started >= args.duration:
                break
    finally:
        stop_event.set()
        source.close()
        distributor.close()
        health.close()
        lock.close()
    return 0


def run_relay(args):
    udp = UdpReceiver(args.listen_host, args.udp_port)
    shared = None if args.no_shm else SharedMemoryLatest.create(args.shm_name)
    recorder = None
    if args.record:
        os.makedirs(os.path.dirname(os.path.abspath(args.record)), exist_ok=True)
        recorder = JsonlRecorder(args.record)
    relay = TelemetryRelay(udp, shared, recorder)
    started = time.monotonic()
    try:
        while not args.duration or time.monotonic() - started < args.duration:
            relay.receive_once()
    finally:
        relay.close()
    print(json.dumps(relay.stats()))
    return 0


def run_client(args):
    udp = None if args.no_udp else UdpReceiver("0.0.0.0", args.udp_port)
    shared = None if args.no_shm else SharedMemoryLatest.attach(args.shm_name)
    started = time.monotonic()
    last_shared_sequence = 0
    try:
        while time.monotonic() - started < args.duration:
            if udp is not None:
                try:
                    data, received_ns = udp.receive()
                    packet = decode_telemetry(data)
                    print(json.dumps({
                        "transport": "udp",
                        "sequence": packet.sequence,
                        "latency_ns": received_ns - packet.timestamp_ns,
                        "decoded": decode_frame(packet.frame),
                    }))
                except TimeoutError:
                    pass
            if shared is not None:
                latest = shared.read()
                if latest is not None and latest["sequence"] != last_shared_sequence:
                    last_shared_sequence = latest["sequence"]
                    output = {key: value for key, value in latest.items() if key != "payload"}
                    output["transport"] = "shared_memory"
                    output["payload_hex"] = latest["payload"].hex()
                    print(json.dumps(output))
    finally:
        if udp is not None:
            udp.close()
        if shared is not None:
            shared.close()
    return 0


def run_phases(args):
    result = analyze_jsonl(args.input, require_crc=not args.allow_unverified)
    if args.output:
        os.makedirs(os.path.dirname(os.path.abspath(args.output)), exist_ok=True)
        with open(args.output, "w") as output:
            json.dump(result, output, indent=2, ensure_ascii=False)
            output.write("\n")
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0 if result["stats"]["used"] else 2


def run_simulate_flight(args):
    records = simulate_mission_records(cycles=args.cycles, rate_hz=args.rate_hz,
                                       noise_std=args.noise_std,
                                       drop_probability=args.drop_probability)
    write_simulated_jsonl(args.output, records)
    result = analyze_records(records)
    if args.analysis:
        os.makedirs(os.path.dirname(os.path.abspath(args.analysis)), exist_ok=True)
        with open(args.analysis, "w") as output:
            json.dump(result, output, indent=2, ensure_ascii=False)
            output.write("\n")
    print(json.dumps({"output": args.output, "records": len(records),
                      "phases": [segment["phase"] for segment in result["segments"]],
                      "stats": result["stats"], "simulated": True}, indent=2))
    return 0


def run_bench_command(args):
    result = run_benchmark(args.count, args.rate_hz, args.output, args.budget_us)
    print(json.dumps(result, indent=2))
    return 0 if result["passed"] else 2


def main():
    parser = argparse.ArgumentParser(prog="x5_mavlink")
    subparsers = parser.add_subparsers(dest="command", required=True)

    bridge = subparsers.add_parser("bridge")
    bridge.add_argument("--port")
    bridge.add_argument("--baud", type=int, default=921600)
    bridge.add_argument("--simulate", action="store_true")
    bridge.add_argument("--udp-host", default="127.0.0.1")
    bridge.add_argument("--udp-port", type=int, default=15000)
    bridge.add_argument("--record")
    bridge.add_argument("--shm-name", default="x5_fc_latest")
    bridge.add_argument("--no-shm", action="store_true")
    bridge.add_argument("--duration", type=float, default=0)
    bridge.add_argument("--heartbeat-timeout", type=float, default=5)
    bridge.set_defaults(handler=run_bridge)

    relay = subparsers.add_parser("relay")
    relay.add_argument("--listen-host", default="0.0.0.0")
    relay.add_argument("--udp-port", type=int, default=15000)
    relay.add_argument("--record")
    relay.add_argument("--shm-name", default="x5_fc_latest")
    relay.add_argument("--no-shm", action="store_true")
    relay.add_argument("--duration", type=float, default=0)
    relay.set_defaults(handler=run_relay)

    client = subparsers.add_parser("client")
    client.add_argument("--udp-port", type=int, default=15000)
    client.add_argument("--shm-name", default="x5_fc_latest")
    client.add_argument("--duration", type=float, default=3.0)
    client.add_argument("--no-udp", action="store_true")
    client.add_argument("--no-shm", action="store_true")
    client.set_defaults(handler=run_client)

    phases = subparsers.add_parser("phases")
    phases.add_argument("--input", required=True)
    phases.add_argument("--output")
    phases.add_argument("--allow-unverified", action="store_true")
    phases.set_defaults(handler=run_phases)

    simulate = subparsers.add_parser("simulate-flight")
    simulate.add_argument("--output", default="generated/simulated-flight.jsonl")
    simulate.add_argument("--analysis", default="generated/simulated-flight-analysis.json")
    simulate.add_argument("--cycles", type=int, default=1)
    simulate.add_argument("--rate-hz", type=int, default=20)
    simulate.add_argument("--noise-std", type=float, default=0.0)
    simulate.add_argument("--drop-probability", type=float, default=0.0)
    simulate.set_defaults(handler=run_simulate_flight)

    bench = subparsers.add_parser("bench")
    bench.add_argument("--count", type=int, default=10000)
    bench.add_argument("--rate-hz", type=int, default=1000)
    bench.add_argument("--output", default="generated/fc-bench.json")
    bench.add_argument("--budget-us", type=int, default=0)
    bench.set_defaults(handler=run_bench_command)
    args = parser.parse_args()
    if args.command == "bridge":
        return args.handler(args)
    if args.command in ("client", "relay"):
        return args.handler(args)
    return args.handler(args) or 0


if __name__ == "__main__":
    raise SystemExit(main())
