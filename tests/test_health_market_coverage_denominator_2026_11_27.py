"""Market Observations coverage denominator (2026-11-27).

`collector._freshness_summary()` counts `with_market` and `never_observed`
over ACTIVE games only — games it is still collecting inside
`ACTIVE_GAME_WINDOW_S`. `tracked_games` also contains DORMANT entries, which
cannot have a live market. The health panel divided the active-game numerator
by the tracked-game denominator, so a healthy 6 of 6 live games read as
"6/22 (27.3%)" and the row went FAILED.

These tests pin the denominator to the same universe as the numerator.
"""
from __future__ import annotations

import time
from datetime import datetime, timezone

from blm_v4.monitoring.health import Inputs, Thresholds, evaluate


def _iso_now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _market_component(market_freshness: dict) -> dict:
    state = {
        "status": "running",
        "tick": 100,
        "last_tick_at": _iso_now(),
        "last_success_at": _iso_now(),
        "snapshots_total": 1000,
        "games_tracked": market_freshness.get("tracked_games", 0),
        "errors": 0,
        "market_freshness": market_freshness,
        "betual_line_worker": {
            "worker_alive": True, "queue_depth": 0,
            "enqueued": 10, "persisted": 10, "failed": 0, "dropped": 0,
        },
        "fast_cycle": {"tick_s": 5.0},
    }
    report = evaluate(Inputs(
        now=time.time(),
        state=state,
        state_age_s=1.0,
        unit={"active": True, "pid": 4321, "n_restarts": 0},
        backend={"ok": True, "status": 200, "latency_ms": 10.0, "marker": True},
        frontend={"ok": True, "status": 200, "latency_ms": 10.0, "marker": True},
        db={"ok": True, "size_bytes": 1, "wal": True},
        host={"cpu_pct": 10.0, "ram_pct": 10.0, "disk_free_pct": 50.0},
        snapshot_history=[],
    ), Thresholds())
    return next(c for c in report["components"] if c["key"] == "market")


def test_dormant_games_do_not_dilute_live_coverage():
    """The 2026-11-27 panel: 22 tracked, 16 dormant, 6 active, all 6 with a market."""
    comp = _market_component({
        "tracked_games": 22, "dormant_games": 16, "active_games": 6,
        "with_market": 6, "never_observed": 0,
    })
    assert comp["state"] == "HEALTHY"
    assert comp["metrics"]["coverage_pct"] == 100.0
    assert comp["detail"] == "6/6 live games with market (100.0%)"


def test_real_shortfall_in_active_games_still_fails():
    """Genuine degradation must not be masked by the denominator change."""
    comp = _market_component({
        "tracked_games": 20, "dormant_games": 10, "active_games": 10,
        "with_market": 4, "never_observed": 6,
    })
    assert comp["state"] == "FAILED"
    assert comp["metrics"]["coverage_pct"] == 40.0
    assert comp["detail"] == "4/10 live games with market (40.0%)"


def test_legacy_state_without_active_games_falls_back_to_tracked():
    comp = _market_component({"tracked_games": 10, "with_market": 5})
    assert comp["metrics"]["coverage_pct"] == 50.0
    assert comp["state"] == "DEGRADED"


def test_no_active_games_is_unknown_not_failed():
    comp = _market_component({
        "tracked_games": 0, "dormant_games": 0, "active_games": 0,
        "with_market": 0, "never_observed": 0,
    })
    assert comp["state"] == "UNKNOWN"
    assert comp["metrics"]["coverage_pct"] is None
