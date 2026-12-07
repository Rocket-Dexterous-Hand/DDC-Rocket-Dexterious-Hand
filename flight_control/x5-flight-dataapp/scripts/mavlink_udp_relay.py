#!/usr/bin/env python3
import argparse
import selectors
import socket
import time

import serial


ALLOWED_MESSAGES = {0, 4, 20, 21, 111}
ALLOWED_COMMANDS = {511, 512, 520}


def allowed_datagram(data):
    offset = 0
    while offset < len(data):
        if len(data) - offset < 8:
            return False
        marker = data[offset]
        if marker == 0xFD:
            if len(data) - offset < 12:
                return False
            length = data[offset + 1]
            signature = 13 if data[offset + 2] & 1 else 0
            end = offset + 12 + length + signature
            message_id = int.from_bytes(data[offset + 7:offset + 10], "little")
            payload = data[offset + 10:offset + 10 + length]
        elif marker == 0xFE:
            length = data[offset + 1]
            end = offset + 8 + length
            message_id = data[offset + 5]
            payload = data[offset + 6:offset + 6 + length]
        else:
            return False
        if end > len(data):
            return False
        if message_id == 76:
            if len(payload) < 30 or int.from_bytes(payload[28:30], "little") not in ALLOWED_COMMANDS:
                return False
        elif message_id not in ALLOWED_MESSAGES:
            return False
        offset = end
    return offset == len(data)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--serial", required=True)
    parser.add_argument("--baud", type=int, default=115200)
    parser.add_argument("--listen", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=16000)
    parser.add_argument("--peer", required=True)
    parser.add_argument("--duration", type=float, default=60)
    args = parser.parse_args()
    connection = serial.Serial(args.serial, args.baud, timeout=0)
    udp = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    udp.bind((args.listen, args.port))
    udp.setblocking(False)
    peer = (args.peer, args.port)
    last_client = None
    stats = {"client_to_fc_packets": 0, "fc_to_client_packets": 0,
             "rejected_packets": 0, "bytes_from_fc": 0}
    selector = selectors.DefaultSelector()
    selector.register(udp, selectors.EVENT_READ)
    selector.register(connection, selectors.EVENT_READ)
    deadline = time.monotonic() + args.duration if args.duration else None
    try:
        while deadline is None or time.monotonic() < deadline:
            for key, _ in selector.select(timeout=0.2):
                if key.fileobj is udp:
                    data, address = udp.recvfrom(65535)
                    if address[0] != args.peer or not allowed_datagram(data):
                        stats["rejected_packets"] += 1
                        continue
                    last_client = address
                    connection.write(data)
                    stats["client_to_fc_packets"] += 1
                else:
                    data = connection.read(65535)
                    if not data:
                        continue
                    stats["bytes_from_fc"] += len(data)
                    if last_client is not None or peer is not None:
                        udp.sendto(data, last_client or peer)
                        stats["fc_to_client_packets"] += 1
    finally:
        connection.close()
        udp.close()
    print(stats)


if __name__ == "__main__":
    main()
