"""Passes connections on to a model server elsewhere in the building.

In the container setup the records live in a network without a way out. This is the one door, and it
opens only to private addresses, looked up anew for every connection.
"""

from __future__ import annotations

import asyncio
import logging

from .netguard import private_addresses

log = logging.getLogger("synopsis")


async def _pump(source: asyncio.StreamReader, target: asyncio.StreamWriter) -> None:
    try:
        while data := await source.read(65536):
            target.write(data)
            await target.drain()
        if target.can_write_eof():
            target.write_eof()
    except OSError:
        target.close()


async def open_way(port: int, server: str, host: str = "0.0.0.0") -> asyncio.Server:
    name, _, number = server.rpartition(":")

    async def pass_on(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            address = (await asyncio.to_thread(private_addresses, name, int(number)))[0]
            far_reader, far_writer = await asyncio.open_connection(address, int(number))
        except (OSError, RuntimeError) as e:
            log.error("No way to %s: %s", server, e)
            writer.close()
            return
        await asyncio.gather(_pump(reader, far_writer), _pump(far_reader, writer))
        far_writer.close()
        writer.close()

    return await asyncio.start_server(pass_on, host, port)


def run(ways: list[tuple[int, str]]) -> None:
    async def forever() -> None:
        servers = [await open_way(port, server) for port, server in ways]
        await asyncio.gather(*(s.serve_forever() for s in servers))

    asyncio.run(forever())
