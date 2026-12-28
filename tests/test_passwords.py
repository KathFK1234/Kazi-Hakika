import os
import re
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from app.services import passwords


def test_hashing_is_capped_at_four_at_a_time(monkeypatch: object) -> None:
    active = 0
    peak = 0
    lock = threading.Lock()
    real = passwords._hasher

    class SlowHasher:
        def hash(self, password: str) -> str:
            return slow_hash(password)

    def slow_hash(password: str) -> str:
        nonlocal active, peak
        with lock:
            active += 1
            peak = max(peak, active)
        time.sleep(0.05)
        with lock:
            active -= 1
        return real.hash(password)

    monkeypatch.setattr(passwords, "_hasher", SlowHasher())  # type: ignore[attr-defined]
    threads = [
        threading.Thread(target=passwords.hash_password, args=(f"password {i}",)) for i in range(12)
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert 1 < peak <= passwords.MAX_CONCURRENT_HASHES


def test_verify_round_trip_and_unknown_user() -> None:
    h = passwords.hash_password("correct horse battery")
    assert h.startswith("$argon2id$v=19$m=19456,t=2,p=1$")
    assert passwords.verify_password(h, "correct horse battery")
    assert not passwords.verify_password(h, "wrong")
    assert not passwords.verify_password(None, "anything")
    assert not passwords.verify_password("not-a-hash", "anything")


HASHES_ON_MANY_THREADS = """
import random, time
from concurrent.futures import ThreadPoolExecutor
from app.services.passwords import hash_password

def resident():
    with open("/proc/self/statm") as f:
        return int(f.read().split()[1]) * 4 // 1024

def request(i):
    time.sleep(random.random() * 0.01)
    if i % 10 == 0:
        hash_password("x")

before = resident()
with ThreadPoolExecutor(40) as pool:
    for _ in range(3):
        list(pool.map(request, range(400)))
    print(resident() - before)
"""


@pytest.mark.skipif(sys.platform != "linux", reason="reads /proc, and the image is Linux")
def test_a_burst_of_sign_ins_gives_its_memory_back() -> None:
    # With the settings the image runs with: 40 threads are what a server has.
    image = Path("Dockerfile").read_text()
    settings = dict(re.findall(r"(MALLOC_\w+)=(\w+)", image))
    kept = subprocess.run(  # noqa: S603
        [sys.executable, "-c", HASHES_ON_MANY_THREADS],
        env={**os.environ, **settings},
        capture_output=True,
        text=True,
        check=True,
        timeout=60,
    )
    assert int(kept.stdout) < 60
