"""A site that answers one byte at a time must not hold a lookup open."""

import socket
import threading
from collections.abc import Callable, Iterator

import pytest

from app.services import lookups
from app.services.lookups import Fetcher, Target

TRICKLES = {
    "headers": b"HTTP/1.1 200 OK\r\nX: ",
    "body": b"HTTP/1.1 200 OK\r\nContent-Length: 99999\r\n\r\n",
    # The start of a TLS record that never ends.
    "handshake": b"\x16\x03\x03\x40\x00",
}


@pytest.fixture(params=sorted(TRICKLES))
def trickle(request: pytest.FixtureRequest) -> Iterator[tuple[str, int]]:
    server = socket.create_server(("127.0.0.1", 0))
    stop = threading.Event()

    def feed(conn: socket.socket) -> None:
        with conn:
            try:
                conn.recv(4096)
                conn.sendall(TRICKLES[request.param])
                while not stop.wait(0.2):
                    conn.sendall(b"a")
            except OSError:
                return

    def serve() -> None:
        while not stop.is_set():
            try:
                conn, _ = server.accept()
            except OSError:
                return
            threading.Thread(target=feed, args=(conn,), daemon=True).start()

    threading.Thread(target=serve, daemon=True).start()
    yield request.param, server.getsockname()[1]
    stop.set()
    server.close()


def _within(seconds: float, work: Callable[[], object]) -> object:
    result: list[object] = []
    thread = threading.Thread(target=lambda: result.append(work()), daemon=True)
    thread.start()
    thread.join(seconds)
    assert not thread.is_alive(), "still waiting long past the deadline"
    return result[0]


def test_a_trickle_is_hung_up_on(trickle: tuple[str, int], monkeypatch: pytest.MonkeyPatch) -> None:
    kind, port = trickle
    https = kind == "handshake"
    target = Target(f"{'https' if https else 'http'}://127.0.0.1:{port}/", "x.com", "x.com", https)
    monkeypatch.setattr(lookups, "resolve_target", lambda url, resolver: target)
    monkeypatch.setattr(lookups, "TIMEOUT_SECONDS", 1.0)
    # A link check never reads the body, so that one opens.
    opens = True if kind == "body" else None
    assert _within(4, lambda: Fetcher().link_opens("http://x.com/")) is opens
    assert _within(4, lambda: Fetcher().rdap_registered_on("x.com")) == (False, None)
