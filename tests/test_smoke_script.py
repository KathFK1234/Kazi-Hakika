"""scripts/smoke_test.py, run against the app itself, passes and leaves no account."""

import importlib.util
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text
from sqlalchemy.orm import Session, sessionmaker

from app.config import Settings
from app.main import create_app
from app.wait_db import WAIT_SECONDS

SCRIPT = Path(__file__).parent.parent / "scripts" / "smoke_test.py"


def _smoke_test() -> Any:
    """Loaded by path: scripts/ isn't a package."""
    spec = importlib.util.spec_from_file_location("smoke_test", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


INDEX = (
    '<!doctype html><html><head><script src="/theme.js"></script>'
    '<script type="module" src="/assets/index-abc.js"></script></head>'
    '<body><div id="root"></div></body></html>'
)


def test_the_smoke_test_passes_and_deletes_its_account(
    tmp_path: Path,
    settings: Settings,
    app_sessions: sessionmaker[Session],
    owner_engine: Engine,
    capsys: pytest.CaptureFixture[str],
) -> None:
    static = tmp_path / "static"
    (static / "assets").mkdir(parents=True)
    (static / "index.html").write_text(INDEX)
    (static / "assets" / "index-abc.js").write_text("console.log('app')")
    (static / "theme.js").write_text("// theme")
    app = create_app(
        settings.model_copy(update={"base_url": "http://testserver"}), static_dir=static
    )
    app.state.sessionmaker = app_sessions
    _smoke_test().main("http://testserver", TestClient(app))
    out = capsys.readouterr().out
    assert "SMOKE TEST PASSED" in out
    assert "FAIL" not in out
    with owner_engine.connect() as c:
        left = c.execute(text("SELECT count(*) FROM users WHERE email LIKE 'smoke-%'")).scalar()
    assert left == 0


def test_while_invite_only_it_spends_no_invite(
    tmp_path: Path,
    settings: Settings,
    app_sessions: sessionmaker[Session],
    owner_engine: Engine,
    capsys: pytest.CaptureFixture[str],
) -> None:
    static = tmp_path / "static"
    (static / "assets").mkdir(parents=True)
    (static / "index.html").write_text(INDEX)
    (static / "assets" / "index-abc.js").write_text("console.log('app')")
    (static / "theme.js").write_text("// theme")
    app = create_app(
        settings.model_copy(update={"base_url": "http://testserver", "invite_only": True}),
        static_dir=static,
    )
    app.state.sessionmaker = app_sessions
    _smoke_test().main("http://testserver", TestClient(app))
    out = capsys.readouterr().out
    assert "ok   invite-only: sign-up without a code refused (403)" in out
    assert "SMOKE TEST PASSED" in out
    assert "FAIL" not in out
    with owner_engine.connect() as c:
        left = c.execute(text("SELECT count(*) FROM users WHERE email LIKE 'smoke-%'")).scalar()
    assert left == 0


def test_it_waits_for_a_sleeping_site_to_wake(monkeypatch: pytest.MonkeyPatch) -> None:
    """The first request may take as long as a wake; the ones after may not."""
    waits: list[float] = []

    def answer(request: httpx.Request) -> httpx.Response:
        waits.append(request.extensions["timeout"]["read"])
        if request.url.path == "/health":
            return httpx.Response(200, json={"status": "ok"})
        return httpx.Response(500)

    smoke, real = _smoke_test(), httpx.Client
    monkeypatch.setattr(
        smoke.httpx, "Client", lambda **kw: real(transport=httpx.MockTransport(answer), **kw)
    )
    with pytest.raises(SystemExit):
        smoke.main("http://asleep.example")
    assert waits == [smoke.WAKE_SECONDS, smoke.TIMEOUT_SECONDS]
    assert smoke.WAKE_SECONDS > WAIT_SECONDS
