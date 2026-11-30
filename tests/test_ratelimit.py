import pytest
from fastapi.testclient import TestClient

from app.services.ratelimit import Limit, RateLimiter
from tests.conftest import make_settings

LIMIT = Limit("test", 3, 60)


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def make(max_keys: int = 50_000) -> tuple[RateLimiter, Clock]:
    limiter = RateLimiter(max_keys=max_keys)
    clock = Clock()
    limiter._now = clock
    return limiter, clock


def test_counts_up_to_the_limit_then_refuses() -> None:
    limiter, _ = make()
    assert [limiter.hit(LIMIT, "k") for _ in range(4)] == [True, True, True, False]
    assert limiter.blocked(LIMIT, "k")
    assert not limiter.blocked(LIMIT, "other")


def test_window_resets() -> None:
    limiter, clock = make()
    for _ in range(3):
        limiter.hit(LIMIT, "k")
    assert limiter.retry_after(LIMIT, "k") == 61
    clock.now += 30
    assert limiter.retry_after(LIMIT, "k") == 31
    clock.now += 31
    assert not limiter.blocked(LIMIT, "k")
    assert limiter.hit(LIMIT, "k")


def test_blocked_does_not_count() -> None:
    limiter, _ = make()
    for _ in range(10):
        limiter.blocked(LIMIT, "k")
    assert limiter.hit(LIMIT, "k")


def test_memory_is_capped_and_live_counters_survive() -> None:
    limiter, clock = make(max_keys=10)
    limiter.hit(LIMIT, "old")
    clock.now += 4000  # "old" is now over an hour stale
    for i in range(9):
        limiter.hit(LIMIT, f"k{i}")
    for _ in range(3):
        limiter.hit(LIMIT, "busy")
    # Adding one more key evicts the stale entry first, not live ones.
    limiter.hit(LIMIT, "new")
    assert ("test", "old") not in limiter._hits
    assert limiter.blocked(LIMIT, "busy")
    for i in range(100):
        limiter.hit(LIMIT, f"flood{i}")
    assert len(limiter._hits) <= 10


@pytest.mark.parametrize(
    ("address", "counted_as"),
    [
        ("203.0.113.7", "203.0.113.7"),
        ("2001:db8:1:2::1", "2001:db8:1:2::/64"),
        ("2001:db8:1:2:ffff:ffff:ffff:ffff", "2001:db8:1:2::/64"),
        ("2001:db8:1:3::1", "2001:db8:1:3::/64"),
        ("::ffff:203.0.113.7", "203.0.113.7"),
        ("fe80::1%eth0", "fe80::/64"),
        ("testclient", "testclient"),
        ("x" * 500, "x" * 64),
    ],
)
def test_limits_count_an_ipv6_network_as_one_address(address: str, counted_as: str) -> None:
    from app.deps import _network

    assert _network(address) == counted_as


def test_changing_ipv6_address_does_not_reset_a_limit(client: TestClient) -> None:
    client.app.state.settings = make_settings(  # type: ignore[attr-defined]
        trusted_proxy_hops=1,
        database_url=client.app.state.settings.database_url,  # type: ignore[attr-defined]
    )
    codes = [
        client.post(
            "/api/check", json={"text": "hi"}, headers={"X-Forwarded-For": f"2001:db8::{i:x}"}
        ).status_code
        for i in range(1, 13)
    ]
    assert codes[:10] == [200] * 10 and codes[10:] == [429, 429]


def test_a_flood_of_keys_does_not_reset_a_day_long_limit() -> None:
    limiter = RateLimiter(max_keys=10)
    clock = [0.0]
    limiter._now = lambda: clock[0]
    day = Limit("day", 1, 86400)
    assert limiter.hit(day, "me") and not limiter.hit(day, "me")
    for hour in range(1, 20):
        clock[0] = hour * 3601.0
        for i in range(40):
            limiter.hit(Limit("short", 5, 60), f"{hour}-{i}")
        assert not limiter.hit(day, "me"), hour
    assert len(limiter._hits) <= 10
    clock[0] = 86400.0
    assert limiter.hit(day, "me")


def test_a_made_up_forwarded_line_above_the_proxys_is_ignored() -> None:
    from types import SimpleNamespace

    from starlette.requests import Request

    from app.deps import client_ip
    from tests.conftest import make_settings

    state = SimpleNamespace(settings=make_settings(trusted_proxy_hops=1))
    lines = [(b"x-forwarded-for", b"6.6.6.6"), (b"x-forwarded-for", b"41.90.0.1")]
    scope = {"type": "http", "headers": lines, "app": SimpleNamespace(state=state)}
    assert client_ip(Request({**scope, "client": ("10.0.0.1", 1)})) == "41.90.0.1"
