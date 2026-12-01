"""uvicorn's HTTP protocol with a deadline and a size limit for request heads.

uvicorn waits for headers for as long as they take, and the server takes 64
connections and can't sleep while one is open, so a few dozen half-sent
requests would keep everyone else out. (Bodies: BodySizeLimitMiddleware.)
Used by scripts/start-web.sh: uvicorn --http app.server:DeadlineProtocol
"""

import asyncio

from uvicorn.protocols.http.httptools_impl import HttpToolsProtocol


class DeadlineProtocol(HttpToolsProtocol):
    # For the whole head of a request, however it is spread out.
    header_seconds = 15.0
    # Nor does uvicorn limit its size: it is held in memory until it ends.
    header_bytes = 64 * 1024

    _head_read = 0
    _timer: asyncio.TimerHandle | None = None
    _awaiting_head = True

    def connection_made(self, transport: asyncio.Transport) -> None:  # type: ignore[override]
        super().connection_made(transport)
        self._arm()

    def data_received(self, data: bytes) -> None:
        was_awaiting = self._awaiting_head
        super().data_received(data)
        # Both before and after: otherwise these bytes were (partly) a body's.
        if was_awaiting and self._awaiting_head:
            self._head_read += len(data)
            if self._head_read > self.header_bytes and not self.transport.is_closing():
                self.transport.close()
                return
        # While an answer is on its way, uvicorn's own keep-alive timer follows it.
        idle = self.cycle is None or self.cycle.response_complete
        if idle:
            # A new head, or the rest of a body nobody is reading any more
            # (a refusal can be sent before all of it is in).
            self._arm()

    def on_headers_complete(self) -> None:
        self._awaiting_head = False
        self._head_read = 0
        self._disarm()
        super().on_headers_complete()

    def on_message_complete(self) -> None:
        super().on_message_complete()
        self._awaiting_head = True
        # The rest of an unread body is in: what follows gets its own time.
        self._disarm()

    def connection_lost(self, exc: Exception | None) -> None:
        self._disarm()
        super().connection_lost(exc)

    def _arm(self) -> None:
        # Set once per request: more bytes don't buy more time.
        if self._timer is None and not self.transport.is_closing():
            self._timer = self.loop.call_later(self.header_seconds, self._too_slow)

    def _disarm(self) -> None:
        if self._timer is not None:
            self._timer.cancel()
            self._timer = None

    def _too_slow(self) -> None:
        self._timer = None
        self.transport.close()
