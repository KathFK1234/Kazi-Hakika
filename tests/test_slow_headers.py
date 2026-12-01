"""Connections that never finish their request headers are closed."""

import socket
import threading
import time
from collections.abc import Iterator
from pathlib import Path

import pytest
import uvicorn

from app.server import DeadlineProtocol

SECONDS = 0.6


class Quick(DeadlineProtocol):
    header_seconds = SECONDS


async def _app(scope, receive, send):  # type: ignore[no-untyped-def]
    # /early answers without reading what was sent.
    while scope["path"] != "/early" and (await receive()).get("more_body"):
        pass
    await send(
        {"type": "http.response.start", "status": 200, "headers": [(b"content-length", b"2")]}
    )
    await send({"type": "http.response.body", "body": b"ok"})


@pytest.fixture(params=["asyncio", "uvloop"])
def address(request: pytest.FixtureRequest) -> Iterator[tuple[str, int]]:
    config = uvicorn.Config(
        _app, host="127.0.0.1", port=0, log_level="warning", http=Quick, loop=request.param,
        lifespan="off", timeout_keep_alive=5, limit_concurrency=8,
    )  # fmt: skip
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    while not server.started:
        time.sleep(0.02)
    yield server.servers[0].sockets[0].getsockname()
    server.should_exit = True
    thread.join(10)


def _closed_after(s: socket.socket) -> float:
    """Seconds until the server hangs up (the socket's own timeout is the cap)."""
    started = time.monotonic()
    while s.recv(4096):
        pass
    return time.monotonic() - started


def _answers(s: socket.socket, count: int = 1) -> None:
    """Reads whole answers: the head and the body can arrive apart."""
    got = b""
    while got.count(b"200 OK") < count or not got.endswith(b"ok"):
        chunk = s.recv(4096)
        assert chunk, got
        got += chunk


@pytest.mark.parametrize("sent", [b"", b"GET / HT", b"GET / HTTP/1.1\r\nHost: x\r\nA: b", b"\r\n"])
def test_a_head_that_never_ends(address: tuple[str, int], sent: bytes) -> None:
    with socket.create_connection(address, timeout=4) as s:
        s.sendall(sent)
        assert SECONDS * 0.5 < _closed_after(s) < 2.5


def test_a_trickle_buys_no_more_time(address: tuple[str, int]) -> None:
    with socket.create_connection(address, timeout=4) as s:
        started = time.monotonic()
        s.sendall(b"GET / HTTP/1.1\r\nHost: x\r\nA: ")
        with pytest.raises(OSError):
            while time.monotonic() - started < 4:
                s.sendall(b"a")
                time.sleep(0.1)
        assert time.monotonic() - started < 3


@pytest.mark.parametrize("second", [b"\r\n", b"GET / HT"])
def test_on_a_connection_that_has_already_been_answered(
    address: tuple[str, int], second: bytes
) -> None:
    with socket.create_connection(address, timeout=4) as s:
        s.sendall(b"GET / HTTP/1.1\r\nHost: x\r\n\r\n")
        _answers(s)
        s.sendall(second)
        assert _closed_after(s) < 2.5


def test_a_body_still_coming_after_the_answer(address: tuple[str, int]) -> None:
    with socket.create_connection(address, timeout=4) as s:
        s.sendall(b"POST /early HTTP/1.1\r\nHost: x\r\nContent-Length: 9999\r\n\r\na")
        _answers(s)
        started = time.monotonic()
        with pytest.raises(OSError):
            while time.monotonic() - started < 4:
                s.sendall(b"a")
                time.sleep(0.1)
        assert time.monotonic() - started < 3


def test_a_body_that_does_arrive_after_the_answer(address: tuple[str, int]) -> None:
    with socket.create_connection(address, timeout=4) as s:
        for _ in range(3):
            s.sendall(b"POST /early HTTP/1.1\r\nHost: x\r\nContent-Length: 4\r\n\r\nab")
            _answers(s)
            s.sendall(b"cd")
            time.sleep(0.1)
        s.sendall(b"GET / HTTP/1.1\r\nHost: x\r\n\r\n")
        _answers(s)


def test_ordinary_requests_are_untouched(address: tuple[str, int]) -> None:
    with socket.create_connection(address, timeout=4) as s:
        for _ in range(3):
            # Slower than the deadline between requests: keep-alive's business.
            s.sendall(b"GET / HTTP/1.1\r\nHost: x\r\n\r\n")
            _answers(s)
            time.sleep(SECONDS * 1.5)
        # A slow body isn't a slow head.
        s.sendall(b"POST / HTTP/1.1\r\nHost: x\r\nContent-Length: 4\r\n\r\nab")
        time.sleep(SECONDS * 2)
        s.sendall(b"cd")
        _answers(s)
        # Two at once, answered in turn.
        s.sendall(b"GET / HTTP/1.1\r\nHost: x\r\n\r\n" * 2)
        _answers(s, 2)


def test_half_sent_requests_do_not_keep_others_out(address: tuple[str, int]) -> None:
    held = [socket.create_connection(address, timeout=4) for _ in range(8)]
    for s in held:
        s.sendall(b"GET / HTTP/1.1\r\n")

    def get() -> bytes:
        with socket.create_connection(address, timeout=4) as s:
            s.sendall(b"GET / HTTP/1.1\r\nHost: x\r\nConnection: close\r\n\r\n")
            got = b""
            while chunk := s.recv(4096):
                got += chunk
            return got

    assert b"503" in get()
    time.sleep(SECONDS * 2)
    assert b"200 OK" in get()
    for s in held:
        s.close()


def test_a_head_past_the_size_limit_is_cut_off(address: tuple[str, int]) -> None:
    with socket.create_connection(address, timeout=4) as s:
        sent = 0
        with pytest.raises(OSError):
            s.sendall(b"GET / HTTP/1.1\r\nHost: x\r\nA: ")
            while sent < 50_000_000:
                s.sendall(b"a" * 50_000)
                sent += 50_000
        assert sent < 20_000_000


def test_big_bodies_are_not_counted_as_heads(address: tuple[str, int]) -> None:
    with socket.create_connection(address, timeout=4) as s:
        for _ in range(3):
            s.sendall(b"POST / HTTP/1.1\r\nHost: x\r\nContent-Length: 300000\r\n\r\n")
            s.sendall(b"b" * 300_000)
            _answers(s)
        s.sendall(b"GET / HTTP/1.1\r\nHost: x\r\nA: " + b"a" * 30_000 + b"\r\n\r\n")
        _answers(s)


def test_only_heads_are_counted_and_each_afresh(
    address: tuple[str, int], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(Quick, "header_bytes", 1000)
    with socket.create_connection(address, timeout=4) as s:
        for _ in range(4):
            s.sendall(b"POST / HTTP/1.1\r\nHost: x\r\nContent-Length: 5000\r\n\r\n")
            time.sleep(0.05)
            s.sendall(b"b" * 5000)  # more than a head may be, in one read
            _answers(s)
        for _ in range(4):
            s.sendall(b"GET / HTTP/1.1\r\nHost: x\r\nA: " + b"a" * 600)
            time.sleep(0.05)
            s.sendall(b"\r\n\r\n")
            _answers(s)


def test_a_head_in_pieces_leaves_no_timer_behind(address: tuple[str, int]) -> None:
    with socket.create_connection(address, timeout=4) as s:
        for piece in (b"POST / HTTP/1.1\r\n", b"Host: x\r\n", b"Content-Length: 2\r\n\r\n"):
            s.sendall(piece)
            time.sleep(0.05)
        time.sleep(SECONDS * 1.5)  # its body is still to come
        s.sendall(b"ab")
        _answers(s)


def test_the_server_is_started_with_it() -> None:
    start = Path("scripts/start-web.sh").read_text(encoding="utf-8")
    assert "--http app.server:DeadlineProtocol" in start
