"""The site the browser tests and the evaluation use takes its database with it."""

import os
import signal
import socket
import subprocess
import sys
import time

import httpx
import psycopg
import pytest

from tests.conftest import _admin_url


def _test_databases(admin: str) -> set[str]:
    with psycopg.connect(admin.replace("+psycopg", ""), autocommit=True) as c:
        rows = c.execute("SELECT datname FROM pg_database WHERE datname LIKE 'kazi_test_%'")
        return {name for (name,) in rows}


@pytest.mark.parametrize("stop", [signal.SIGTERM, signal.SIGINT], ids=["kill", "ctrl-c"])
def test_stopping_the_site_removes_its_database(stop: signal.Signals) -> None:
    admin = _admin_url()
    if not admin:
        pytest.skip("TEST_ADMIN_DATABASE_URL not set")
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    before = _test_databases(admin)
    site = subprocess.Popen(  # noqa: S603 (our own command)
        [sys.executable, "-m", "tests.ask_site", str(port)],
        env=os.environ | {"TEST_ADMIN_DATABASE_URL": admin},
        stderr=subprocess.DEVNULL,
    )
    try:
        for _ in range(240):
            assert site.poll() is None, "the site did not start"
            try:
                httpx.get(f"http://127.0.0.1:{port}/health", timeout=1)
                break
            except httpx.TransportError:
                time.sleep(0.25)
        assert len(_test_databases(admin) - before) == 1
        site.send_signal(stop)
        site.wait(20)
    finally:
        site.kill()
    assert _test_databases(admin) == before
