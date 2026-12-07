import asyncio
import socket

import httpx
import pytest
from pydantic import ValidationError

from financial_budget_mcp.config import ServiceConfig
from financial_budget_mcp.transport import MssTransport


async def test_mss_is_announced_before_connect_and_large_response_is_complete():
    observed = []
    body = b"x" * 80000

    async def serve(reader, writer):
        try:
            observed.append(writer.get_extra_info("socket").getsockopt(socket.IPPROTO_TCP, socket.TCP_MAXSEG))
            await reader.readuntil(b"\r\n\r\n")
            writer.write(b"HTTP/1.1 200 OK\r\nConnection: close\r\nContent-Length: 80000\r\n\r\n" + body)
            await writer.drain()
        finally:
            writer.close()
            await writer.wait_closed()

    async with await asyncio.start_server(serve, "127.0.0.1", 0) as server:
        port = server.sockets[0].getsockname()[1]
        async with httpx.AsyncClient(transport=MssTransport(1460), trust_env=False) as client:
            response = await client.get(f"http://127.0.0.1:{port}")
        assert response.content == body
        assert 0 < observed[0] <= 1460


@pytest.mark.parametrize(
    "origin,mss", [("http://oa.example", 1460), ("http://127.0.0.1", True), ("http://127.0.0.1", 535), ("http://127.0.0.1", 1461)]
)
def test_invalid_mss_configuration_fails_at_boundary(origin, mss):
    with pytest.raises(ValidationError):
        ServiceConfig(api_origin=origin, discovery_token_file="/unused", query_token_file="/unused", tcp_max_segment_size=mss)


async def test_read_timeout_and_cancellation_close_connections():
    closed = asyncio.Queue()
    received = asyncio.Event()

    async def serve(reader, writer):
        try:
            await reader.readuntil(b"\r\n\r\n")
            received.set()
            await reader.read()
        finally:
            writer.close()
            await writer.wait_closed()
            closed.put_nowait(True)

    async with await asyncio.start_server(serve, "127.0.0.1", 0) as server:
        url = f"http://127.0.0.1:{server.sockets[0].getsockname()[1]}"
        async with httpx.AsyncClient(transport=MssTransport(1460), timeout=0.05) as client:
            with pytest.raises(httpx.TimeoutException):
                await client.get(url)
            assert await asyncio.wait_for(closed.get(), 2)
            received.clear()
            request = asyncio.create_task(client.get(url, timeout=5))
            await asyncio.wait_for(received.wait(), 2)
            request.cancel()
            with pytest.raises(asyncio.CancelledError):
                await request
            assert await asyncio.wait_for(closed.get(), 2)
