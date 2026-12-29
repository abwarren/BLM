"""Tests for the fail-closed Opportunity Engine eligibility gate."""

from __future__ import annotations

from blm_v4.anticipatory_opportunity.eligibility import (
    DEFAULT_CUTOFF,
    MARKET_AGE_ABOVE_LIMIT,
    MARKET_AGE_UNKNOWN,
    MARKET_LINE_INVALID,
    MARKET_LINE_MISSING,
    MARKET_STALE,
    MARKET_STATUS_MISSING,
    MARKET_STATUS_UNKNOWN,
    NOT_PREDICTIVE_ELIGIBLE,
    OBS_STATUS_PREFIX,
    POST_CUTOFF,
    PROGRESS_REGRESSION,
    SCORE_MISMATCH,
    SCORE_REGRESSION,
    TERMINAL_ROW,
    TIMESTAMP_REVERSAL,
    filter_eligible_rows,
    row_eligibility,
    summarise_rejections,
)


def _row(**overrides):
    base = {
        "captured_at": "2026-12-01T10:00:00Z",
        "live_total_line": 210.5,
        "market_status": "LIVE",
        "market_age_seconds": 20.0,
        "market_captured_at": "2026-12-01T09:59:40Z",
        "status": "VALID",
        "terminal": 0,
        "predictive_eligible": 1,
        "progress_pct": 40.0,
        "home_score": 44,
        "away_score": 40,
        "total_points": 84,
    }
    base.update(overrides)
    return base


def test_valid_live_pre_cutoff_row_is_eligible():
    res = row_eligibility(_row())
    assert res == {"eligible": True, "reasons": []}


def test_accepts_age_exactly_at_threshold():
    res = row_eligibility(_row(market_age_seconds=300.0))
    assert res["eligible"] is True


def test_refuses_stale_market_line():
    res = row_eligibility(_row(market_status="STALE", market_age_seconds=301.0))
    assert res["eligible"] is False
    assert MARKET_STALE in res["reasons"]
    assert MARKET_AGE_ABOVE_LIMIT in res["reasons"]


def test_refuses_live_status_with_age_over_limit():
    res = row_eligibility(_row(market_status="LIVE", market_age_seconds=301.0))
    assert res["eligible"] is False
    assert MARKET_AGE_ABOVE_LIMIT in res["reasons"]


def test_refuses_missing_market_status_fail_closed():
    res = row_eligibility(_row(market_status=None))
    assert res["eligible"] is False
    assert MARKET_STATUS_MISSING in res["reasons"]


def test_refuses_unknown_market_status_fail_closed():
    res = row_eligibility(_row(market_status="OPEN"))
    assert res["eligible"] is False
    assert MARKET_STATUS_UNKNOWN in res["reasons"]


def test_refuses_missing_market_line():
    res = row_eligibility(_row(live_total_line=None, market_status="MISSING"))
    assert res["eligible"] is False
    assert MARKET_LINE_MISSING in res["reasons"]


def test_refuses_invalid_market_line():
    assert MARKET_LINE_INVALID in row_eligibility(_row(live_total_line=0))["reasons"]
    assert MARKET_LINE_INVALID in row_eligibility(_row(live_total_line=-5))["reasons"]


def test_refuses_unknown_market_age():
    res = row_eligibility(_row(market_age_seconds=None, market_captured_at=None))
    assert res["eligible"] is False
    assert MARKET_AGE_UNKNOWN in res["reasons"]


def test_derives_age_from_timestamps_only_when_status_is_live():
    fresh = _row(market_age_seconds=None, market_captured_at="2026-12-01T09:58:00Z")
    assert row_eligibility(fresh)["eligible"] is True
    old = _row(market_age_seconds=None, market_captured_at="2026-12-01T09:50:00Z")
    assert MARKET_AGE_ABOVE_LIMIT in row_eligibility(old)["reasons"]


def test_refuses_replay_and_missing_clock_observations():
    replay = row_eligibility(_row(status="REPLAY"))
    assert replay["eligible"] is False
    assert OBS_STATUS_PREFIX + "REPLAY" in replay["reasons"]
    missing_clock = row_eligibility(_row(status="MISSING_CLOCK", progress_pct=None))
    assert missing_clock["eligible"] is False
    assert OBS_STATUS_PREFIX + "MISSING_CLOCK" in missing_clock["reasons"]


def test_refuses_post_cutoff_rows():
    res = row_eligibility(_row(captured_at="2026-12-19T22:12:37Z"))
    assert res["eligible"] is False
    assert POST_CUTOFF in res["reasons"]
    # exact cutoff is excluded
    at_cutoff = row_eligibility(_row(captured_at=DEFAULT_CUTOFF))
    assert at_cutoff["eligible"] is False
    assert POST_CUTOFF in at_cutoff["reasons"]


def test_refuses_terminal_and_non_predictive_rows():
    assert TERMINAL_ROW in row_eligibility(_row(terminal=1))["reasons"]
    assert NOT_PREDICTIVE_ELIGIBLE in row_eligibility(_row(predictive_eligible=0))["reasons"]


def test_refuses_score_mismatch():
    res = row_eligibility(_row(home_score=44, away_score=40, total_points=85))
    assert res["eligible"] is False
    assert SCORE_MISMATCH in res["reasons"]


def test_filter_keeps_order_and_reports_sequence_regressions():
    def _scored(ts, progress, total, **kw):
        return _row(captured_at=ts, progress_pct=progress, total_points=total,
                    home_score=total // 2, away_score=total - total // 2, **kw)
    rows = [
        _scored("2026-12-01T10:00:00Z", 40.0, 84),
        _scored("2026-12-01T10:01:00Z", 45.0, 90),
        _scored("2026-12-01T10:00:30Z", 46.0, 92),  # ts reversal
        _scored("2026-12-01T10:02:00Z", 44.0, 92),  # progress regression
        _scored("2026-12-01T10:03:00Z", 50.0, 88),  # score regression
        _scored("2026-12-01T10:04:00Z", 55.0, 96),
    ]
    accepted, rejected = filter_eligible_rows(rows)
    assert [r["progress_pct"] for r in accepted] == [40.0, 45.0, 55.0]
    reasons = {r["index"]: r["reasons"] for r in rejected}
    assert TIMESTAMP_REVERSAL in reasons[2]
    assert PROGRESS_REGRESSION in reasons[3]
    assert SCORE_REGRESSION in reasons[4]


def test_stale_row_does_not_reset_sequence_baseline():
    rows = [
        _row(captured_at="2026-12-01T10:00:00Z", progress_pct=40.0, total_points=84),
        _row(captured_at="2026-12-01T10:01:00Z", progress_pct=45.0, total_points=90,
             home_score=45, away_score=45,
             market_status="STALE", market_age_seconds=600.0),
        _row(captured_at="2026-12-01T10:02:00Z", progress_pct=39.0, total_points=90,
             home_score=45, away_score=45),
    ]
    accepted, rejected = filter_eligible_rows(rows)
    assert len(accepted) == 1
    assert PROGRESS_REGRESSION in rejected[1]["reasons"]


def test_summarise_rejections_counts_all_reasons():
    rows = [
        _row(market_status="STALE", market_age_seconds=600.0),
        _row(status="REPLAY"),
        _row(captured_at="2026-12-19T00:00:00Z"),
    ]
    _, rejected = filter_eligible_rows(rows)
    counts = summarise_rejections(rejected)
    assert counts["MARKET_STALE"] == 1
    assert counts["MARKET_AGE_ABOVE_LIMIT"] == 1
    assert counts["OBS_STATUS_REPLAY"] == 1
    assert counts["POST_CUTOFF"] == 1
