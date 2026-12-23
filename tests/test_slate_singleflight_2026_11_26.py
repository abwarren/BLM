"""One slate build per cache miss, even under a slow build (2026-11-26).

The dashboard polls /api/slate every ~2 s.  When a build takes minutes, every
polling thread that arrives while the cache is cold starts ANOTHER full scan:
40 concurrent api_slate threads were measured in blm-server, starving
/api/v4/status past the dashboard's 8 s abort and producing the amber
"API/DATA UNAVAILABLE" banner even though the collector heartbeat was fresh.

A TTL cache alone cannot prevent that: it only protects the interval AFTER a
build finishes.  This test pins the requirement that a cache miss waits for
the in-progress build and consumes its result instead of building again.

Read-only: build_slate is replaced in-process; no DB is opened.
"""
import threading
import time

from blm_v4.betting import slate

KEY = ("/prod.db", "/clean.db", 120.0)


def test_concurrent_cold_misses_share_one_build(monkeypatch):
    calls = []
    started = threading.Event()
    release = threading.Event()

    def slow_build(prod_db, clean_db, lookback_s):
        calls.append(1)
        started.set()
        assert release.wait(5), "the test's release gate was never opened"
        return {"games": ["built"]}

    monkeypatch.setattr(slate, "build_slate", slow_build)
    monkeypatch.setattr(slate, "_cache", {})
    monkeypatch.setattr(slate, "_cache_lock", threading.Lock())

    results = []
    threads = [threading.Thread(target=lambda: results.append(
        slate.cached_slate(*KEY))) for _ in range(8)]
    for t in threads:
        t.start()
    assert started.wait(5)
    time.sleep(0.2)              # let the other seven arrive on the cold cache
    release.set()
    for t in threads:
        t.join(timeout=5)

    assert len(calls) == 1, f"expected 1 build, got {len(calls)}"
    assert len(results) == 8
    assert all(r == {"games": ["built"]} for r in results)


def test_waiters_see_the_leader_failure(monkeypatch):
    """A failed build must not hand waiters a silent `None` payload."""
    started = threading.Event()
    release = threading.Event()

    def failing_build(prod_db, clean_db, lookback_s):
        started.set()
        assert release.wait(5)
        raise RuntimeError("build exploded")

    monkeypatch.setattr(slate, "build_slate", failing_build)
    monkeypatch.setattr(slate, "_cache", {})
    monkeypatch.setattr(slate, "_inflight", {})
    monkeypatch.setattr(slate, "_cache_lock", threading.Lock())
    monkeypatch.setattr(slate, "_inflight_lock", threading.Lock())

    errors = []
    def wait_for_leader():
        try:
            slate.cached_slate(*KEY)
        except RuntimeError as exc:
            errors.append(str(exc))

    leader = threading.Thread(target=wait_for_leader)
    leader.start()
    assert started.wait(5)
    waiter = threading.Thread(target=wait_for_leader)
    waiter.start()
    time.sleep(0.1)
    release.set()
    leader.join(timeout=5)
    waiter.join(timeout=5)

    assert errors == ["build exploded"] * 2
