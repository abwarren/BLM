"""Projection input provenance for clean_observations.

``blm_pokerbet.db`` has been torn since 2026-11-30: ``main_store.get_snapshots()``
returns ZERO rows for every live game.  ``record_snapshot`` used to feed the
projection from exactly that call, so ``project()`` had no evidence and every
row's ``fair_total`` came back undefined (and before 2026-12-04 the undefined
path fabricated ``100.0``).

The clean DB already holds the authoritative VALID observation series, written
on the same tick from the same snapshot.  These tests pin that ``record_snapshot``
projects from that series, so the dashboard's projection (which is copied
straight out of the clean row) is real even while the pokerbet DB is torn.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from blm_v4.clean_metrics import CleanMetricsStore
from blm_v4.projection import project


class _TornStore:
    """The pokerbet store surface while the DB is torn: empty everywhere."""

    def latest_market_batch(self, source_game_id, market_type="MatchTotal"):
        return []

    def get_snapshots(self, source_game_id, ascending=False):
        return []


def _iso(base: datetime, secs: float) -> str:
    return (base + timedelta(seconds=secs)).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def _record(store, gid, captured_at, home, away, clock, line):
    return store.record_snapshot(
        gid, "BETUAL_NBA", captured_at,
        quarter=1, period_label="1st Quarter", clock=clock,
        home_score=home, away_score=away, game_status="live", source="PokerBet",
        snapshot_total_line=line, snapshot_over_odds=1.90,
        snapshot_under_odds=1.90, main_store=_TornStore(),
    )


@pytest.fixture()
def store(tmp_path):
    return CleanMetricsStore(tmp_path / "clean.db")


def test_projection_is_not_starved_by_torn_pokerbet_db(store):
    base = datetime.now(timezone.utc)
    gid = "G-TORN-INPUT"
    line = 190.5

    # Tick 1: no pace evidence yet.  The observed line is the only evidence,
    # so the projection must anchor to it — NOT to a fabricated 100.0.
    first = _record(store, gid, _iso(base, 0), 0, 0, "12:00", line)
    assert first["status"] == "VALID"
    assert first["fair_total"] is not None
    assert first["fair_total"] != 100.0
    # Line-anchored while there is no pace evidence (half-point quantization
    # may shift by at most half a point).
    assert abs(first["fair_total"] - line) <= 0.5, first["fair_total"]
    assert first["projected_final_total"] == first["fair_total"]

    # Tick 2 with real scoring: a pace now exists, so the projection must be a
    # genuine model output computed from the clean series itself.
    prior = store.valid_observations(gid)
    assert prior, "clean VALID series must exist even with a torn pokerbet DB"
    expected = project(prior, market_override=line)["expected_total"]
    assert expected is not None

    second = _record(store, gid, _iso(base, 120), 6, 4, "10:00", line)
    assert second["fair_total"] == pytest.approx(expected), (
        second["fair_total"], expected
    )
    assert second["fair_total"] != 100.0


def test_projection_tracks_clean_series_across_ticks(store):
    base = datetime.now(timezone.utc)
    gid = "G-TORN-SERIES"
    line = 175.5
    seen = []

    for i, (secs, home, away, clock) in enumerate([
        (0, 0, 0, "12:00"),
        (120, 8, 6, "10:00"),
        (240, 15, 13, "08:00"),
        (360, 24, 20, "06:00"),
    ]):
        prior = store.valid_observations(gid)
        expected = project(prior, market_override=line)["expected_total"]
        row = _record(store, gid, _iso(base, secs), home, away, clock, line)
        assert row["fair_total"] == pytest.approx(expected), (i, row["fair_total"], expected)
        assert row["fair_total"] != 100.0
        seen.append(row["fair_total"])

    # A rising scoring rate must move the projection off the line anchor.
    assert abs(seen[0] - line) <= 0.5
    assert seen[-1] != pytest.approx(line)
    assert seen[-1] >= 24 + 20, "final projection must respect the live score floor"


def test_market_fair_difference_is_derived_from_real_projection(store):
    base = datetime.now(timezone.utc)
    gid = "G-TORN-MFDIFF"
    line = 200.5
    for secs, home, away, clock in [(0, 0, 0, "12:00"), (120, 6, 6, "10:00")]:
        row = _record(store, gid, _iso(base, secs), home, away, clock, line)

    assert row["fair_total"] is not None
    assert row["market_fair_difference"] == pytest.approx(
        round(row["fair_total"] - row["live_total_line"], 2)
    )
