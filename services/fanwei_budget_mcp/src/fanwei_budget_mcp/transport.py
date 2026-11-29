"""Optional pre-connect MSS for numeric OA origins on jumbo-frame networks."""

from __future__ import annotations

import asyncio
import select
import socket
from collections.abc import AsyncIterator
from contextlib import contextmanager

import httpcore
import httpx


@contextmanager
def map_errors():
    try:
        yield
    except httpcore.TimeoutException:
        raise httpx.TimeoutException("upstream transport timeout") from None
    except (httpcore.NetworkError, httpcore.ProtocolError, httpcore.ProxyError, httpcore.UnsupportedProtocol):
        raise httpx.TransportError("upstream transport failed") from None


class NetworkStream(httpcore.AsyncNetworkStream):
    def __init__(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter):
        self.reader, self.writer = reader, writer

    async def read(self, max_bytes, timeout=None):
        try:
            async with asyncio.timeout(timeout):
                return await self.reader.read(max_bytes)
        except TimeoutError:
            raise httpcore.ReadTimeout() from None
        except OSError:
            raise httpcore.ReadError() from None

    async def write(self, buffer, timeout=None):
        try:
            async with asyncio.timeout(timeout):
                self.writer.write(buffer)
                await self.writer.drain()
        except TimeoutError:
            raise httpcore.WriteTimeout() from None
        except OSError:
            raise httpcore.WriteError() from None

    async def aclose(self):
        self.writer.close()
        await self.writer.wait_closed()

    async def start_tls(self, ssl_context, server_hostname=None, timeout=None):
        try:
            async with asyncio.timeout(timeout):
                await self.writer.start_tls(ssl_context, server_hostname=server_hostname, ssl_handshake_timeout=timeout)
        except TimeoutError:
            raise httpcore.ConnectTimeout() from None
        except OSError:
            raise httpcore.ConnectError() from None
        return self

    def get_extra_info(self, info):
        if info == "is_readable":
            sock = self.writer.get_extra_info("socket")
            return self.writer.is_closing() or bool(select.select([sock], [], [], 0)[0])
        return self.writer.get_extra_info({"server_addr": "peername", "client_addr": "sockname"}.get(info, info))


class MssBackend(httpcore.AsyncNetworkBackend):
    def __init__(self, mss: int):
        self.mss = mss

    async def connect_tcp(self, host, port, timeout=None, local_address=None, socket_options=None):
        # Configuration admits numeric IPs only, so no DNS or address fallback is needed.
        sock = socket.socket(socket.AF_INET6 if ":" in host else socket.AF_INET, socket.SOCK_STREAM)
        try:
            sock.setblocking(False)
            sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_MAXSEG, self.mss)
            sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            for option in socket_options or ():
                sock.setsockopt(*option)
            async with asyncio.timeout(timeout):
                await asyncio.get_running_loop().sock_connect(sock, (host, port))
                reader, writer = await asyncio.open_connection(sock=sock)
            return NetworkStream(reader, writer)
        except BaseException as error:
            sock.close()
            if isinstance(error, TimeoutError):
                raise httpcore.ConnectTimeout() from None
            if isinstance(error, OSError):
                raise httpcore.ConnectError() from None
            raise


class ResponseStream(httpx.AsyncByteStream):
    def __init__(self, stream):
        self.stream = stream

    async def __aiter__(self) -> AsyncIterator[bytes]:
        with map_errors():
            async for chunk in self.stream:
                yield chunk

    async def aclose(self):
        with map_errors():
            await self.stream.aclose()


class MssTransport(httpx.AsyncBaseTransport):
    def __init__(self, mss: int):
        self.pool = httpcore.AsyncConnectionPool(
            ssl_context=httpx.create_ssl_context(trust_env=False), network_backend=MssBackend(mss), retries=0
        )

    async def handle_async_request(self, request):
        core_request = httpcore.Request(
            method=request.method,
            url=httpcore.URL(scheme=request.url.raw_scheme, host=request.url.raw_host, port=request.url.port, target=request.url.raw_path),
            headers=request.headers.raw,
            content=request.stream,
            extensions=request.extensions,
        )
        with map_errors():
            response = await self.pool.handle_async_request(core_request)
        return httpx.Response(
            response.status, headers=response.headers, stream=ResponseStream(response.stream), extensions=response.extensions
        )

    async def aclose(self):
        with map_errors():
            await self.pool.aclose()
