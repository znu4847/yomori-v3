"""중계: tailscale 컨테이너의 네트워크 안 127.0.0.1:8710을 붙여 받은 유닉스 소켓(호스트의 관문)으로 잇는다.

Funnel → tailscaled(serve, 127.0.0.1:8710로 넘긴다) → 이 중계 → /run/yomori/gateway.sock → 호스트의 관문.
이 컨테이너가 닿는 호스트 자원은 그 소켓 하나다. 바이트를 그대로 옮기고 아무것도 읽거나 바꾸지 않는다.
"""
import asyncio
import os

LISTEN_HOST = "127.0.0.1"
LISTEN_PORT = int(os.environ.get("RELAY_PORT", "8710"))
SOCKET = os.environ.get("RELAY_SOCKET", "/run/yomori/gateway.sock")
# 동시에 잇는 연결의 상한. 넘는 연결은 자리가 날 때까지 기다린다(관문의 파일 서술자를 다 쓰지 않게)
MAX_CONNECTIONS = int(os.environ.get("RELAY_MAX_CONNECTIONS", "200"))


async def pipe(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    """한쪽에서 읽은 것을 다른 쪽에 쓴다. 읽는 쪽이 끝나면 쓰는 쪽에도 끝(EOF)만 알린다."""
    try:
        while chunk := await reader.read(65536):
            writer.write(chunk)
            await writer.drain()
        if writer.can_write_eof():
            writer.write_eof()
    except OSError:
        pass


def close(writer: asyncio.StreamWriter) -> None:
    try:
        writer.close()
    except Exception:
        pass


async def handle(client_reader: asyncio.StreamReader, client_writer: asyncio.StreamWriter) -> None:
    async with LIMIT:
        await connect(client_reader, client_writer)


async def connect(client_reader: asyncio.StreamReader, client_writer: asyncio.StreamWriter) -> None:
    try:
        upstream_reader, upstream_writer = await asyncio.open_unix_connection(SOCKET)
    except OSError:
        try:
            client_writer.write(b"HTTP/1.1 502 Bad Gateway\r\ncontent-length: 0\r\nconnection: close\r\n\r\n")
            await client_writer.drain()
        except OSError:
            pass
        close(client_writer)
        return
    up = asyncio.create_task(pipe(client_reader, upstream_writer))
    try:
        # 연결의 끝은 관문 쪽이 정한다(응답을 다 보내고 닫거나, 쉬는 연결을 닫는다)
        await pipe(upstream_reader, client_writer)
    finally:
        up.cancel()
        close(upstream_writer)
        close(client_writer)


LIMIT: asyncio.Semaphore


async def main() -> None:
    global LIMIT
    LIMIT = asyncio.Semaphore(MAX_CONNECTIONS)
    server = await asyncio.start_server(handle, LISTEN_HOST, LISTEN_PORT)
    print(f"relay {LISTEN_HOST}:{LISTEN_PORT} -> {SOCKET}", flush=True)
    async with server:
        await server.serve_forever()


if __name__ == "__main__":
    asyncio.run(main())
