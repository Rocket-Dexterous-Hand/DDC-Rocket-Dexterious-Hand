#!/usr/bin/env python3
import argparse
import asyncio
import contextlib
import socket


async def relay(reader, writer):
    sock = writer.get_extra_info("socket")
    if sock is not None:
        sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
    while True:
        data = await reader.read(65536)
        if not data:
            break
        writer.write(data)
        await writer.drain()


async def close_writer(writer):
    if writer is None:
        return
    writer.close()
    try:
        await writer.wait_closed()
    except (ConnectionError, OSError):
        pass


async def handle_client(client_reader, client_writer, target_host, target_port):
    upstream_writer = None
    try:
        upstream_reader, upstream_writer = await asyncio.wait_for(
            asyncio.open_connection(target_host, target_port), timeout=5
        )
        await asyncio.gather(
            relay(client_reader, upstream_writer),
            relay(upstream_reader, client_writer),
        )
    except (asyncio.TimeoutError, ConnectionError, OSError):
        pass
    finally:
        await close_writer(upstream_writer)
        await close_writer(client_writer)


async def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--listen", required=True)
    parser.add_argument("--target", required=True)
    parser.add_argument("--ports", type=int, nargs="+", required=True)
    args = parser.parse_args()
    servers = []
    for port in args.ports:
        server = await asyncio.start_server(
            lambda reader, writer, port=port: handle_client(reader, writer, args.target, port),
            host=args.listen,
            port=port,
            reuse_address=True,
        )
        servers.append(server)
        print(f"forward {args.listen}:{port} -> {args.target}:{port}", flush=True)
    async with contextlib.AsyncExitStack() as stack:
        for server in servers:
            await stack.enter_async_context(server)
        await asyncio.gather(*(server.serve_forever() for server in servers))


if __name__ == "__main__":
    asyncio.run(main())
