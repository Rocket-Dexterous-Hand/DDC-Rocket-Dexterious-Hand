import json
import socket
import struct
import time

from .distribution import TelemetryDistributor, UdpReceiver, UdpSender
from .protocol import decode_telemetry, next_frame
from .sources import SimulatedFrameSource


def percentile(values, fraction):
    if not values:
        return None
    ordered = sorted(values)
    index = max(0, min(len(ordered) - 1, int(len(ordered) * fraction) - 1))
    return ordered[index]


def run_benchmark(count, rate_hz, output_path, budget_us=0):
    receiver = UdpReceiver("127.0.0.1", 0)
    target = receiver.address
    distributor = TelemetryDistributor(UdpSender([target]))
    frame = SimulatedFrameSource().frame_data[0]
    buffer = bytearray(frame)
    parsed = next_frame(buffer)
    latencies = []
    sequences = []
    lost = 0
    started = time.monotonic()
    next_send = started
    try:
        for _ in range(count):
            next_send += 1 / rate_hz
            time.sleep(max(0, next_send - time.monotonic()))
            distributor.publish(parsed)
            try:
                data, received_ns = receiver.receive()
                packet = decode_telemetry(data)
                latencies.append(received_ns - packet.timestamp_ns)
                sequences.append(packet.sequence)
            except (TimeoutError, socket.timeout):
                lost += 1
    finally:
        distributor.close()
        receiver.close()
    elapsed = time.monotonic() - started
    result = {
        "hardware_qualified": False,
        "measurement": "same_host_udp_one_way",
        "frames": count,
        "received": len(latencies),
        "lost": lost,
        "rate_hz": rate_hz,
        "elapsed_s": elapsed,
        "latency_us": {
            "p50": percentile(latencies, 0.50) / 1000 if latencies else None,
            "p99": percentile(latencies, 0.99) / 1000 if latencies else None,
            "p99_9": percentile(latencies, 0.999) / 1000 if latencies else None,
            "p99_99": percentile(latencies, 0.9999) / 1000 if latencies else None,
            "max": percentile(latencies, 1.0) / 1000 if latencies else None,
        },
        "sequence_gaps": sum(1 for a, b in zip(sequences, sequences[1:]) if b != a + 2),
        "duplicates": len(sequences) - len(set(sequences)),
        "budget_us": budget_us,
    }
    result["deadline_misses"] = lost + (
        sum(value > budget_us * 1000 for value in latencies) if budget_us else 0)
    result["passed"] = (
        lost == 0 and result["sequence_gaps"] == 0 and result["duplicates"] == 0
        and (budget_us == 0 or result["latency_us"]["p99_99"] < budget_us)
    )
    with open(output_path, "w") as output:
        json.dump(result, output, indent=2)
        output.write("\n")
    with open(output_path + ".bin", "wb") as raw:
        for latency in latencies:
            raw.write(struct.pack("<Q", latency))
    return result
