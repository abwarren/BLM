from __future__ import annotations
import os, tempfile
from pathlib import Path
import pandas as pd

from ml.second_half_peak.knowledge import (
    build_knowledge_features, KNOWLEDGE_FEATURES, MODEL_KNOWLEDGE_FEATURES,
)
from ml.second_half_peak.rag import build_knowledge_base, retrieve


def _frame():
    return pd.DataFrame([
        {"game_id": "A", "first_seen_at": "2026-01-01T00:00:00Z", "last_seen_at": "2026-01-01T01:00:00Z",
         "halftime_total": 80.0, "second_half_peak_increment": 60.0, "peak_progress": 90.0,
         "volatility": 1.0, "first_half_rate": 4.0, "recent_momentum": 2.0, "imbalance": 5.0,
         "market_total_at_halftime": 180.0},
        {"game_id": "B", "first_seen_at": "2026-01-01T02:00:00Z", "last_seen_at": "2026-01-01T03:00:00Z",
         "halftime_total": 90.0, "second_half_peak_increment": 70.0, "peak_progress": 95.0,
         "volatility": 1.2, "first_half_rate": 4.5, "recent_momentum": 2.2, "imbalance": 6.0,
         "market_total_at_halftime": 190.0},
        {"game_id": "C", "first_seen_at": "2026-01-01T00:30:00Z", "last_seen_at": "2026-01-01T04:00:00Z",
         "halftime_total": 85.0, "second_half_peak_increment": 100.0, "peak_progress": 99.0,
         "volatility": 1.1, "first_half_rate": 4.2, "recent_momentum": 2.1, "imbalance": 5.5,
         "market_total_at_halftime": 185.0},
        {"game_id": "D", "first_seen_at": "2026-01-01T05:00:00Z", "last_seen_at": "2026-01-01T06:00:00Z",
         "halftime_total": 95.0, "second_half_peak_increment": 50.0, "peak_progress": 92.0,
         "volatility": 1.3, "first_half_rate": 4.7, "recent_momentum": 2.3, "imbalance": 7.0,
         "market_total_at_halftime": 195.0},
    ])


def test_knowledge_uses_only_prior_ended_games():
    df = _frame()
    kf = build_knowledge_features(df)
    # A has no prior game
    assert pd.isna(kf.loc[0, "hist_n_games"])
    # B starts at 02:00. Only A ended before 02:00. C ends at 04:00 and must not be used.
    assert kf.loc[1, "hist_n_games"] == 1.0
    assert kf.loc[1, "hist_increment_mean"] == 60.0
    # D starts at 05:00. A, B, C all ended before 05:00.
    assert kf.loc[3, "hist_n_games"] == 3.0
    assert abs(kf.loc[3, "hist_increment_mean"] - (60.0 + 70.0 + 100.0) / 3.0) < 1e-9


def test_knowledge_does_not_use_target_game_outcome():
    df = _frame()
    kf1 = build_knowledge_features(df)
    df2 = df.copy()
    df2.loc[1, "second_half_peak_increment"] = 999.0  # change B's own outcome
    kf2 = build_knowledge_features(df2)
    for c in MODEL_KNOWLEDGE_FEATURES:
        assert pd.isna(kf1.loc[1, c]) and pd.isna(kf2.loc[1, c]) or abs(kf1.loc[1, c] - kf2.loc[1, c]) < 1e-9


def test_knowledge_uses_prior_outcome_change():
    df = _frame()
    kf1 = build_knowledge_features(df)
    df2 = df.copy()
    df2.loc[0, "second_half_peak_increment"] = 50.0  # change A's outcome
    kf2 = build_knowledge_features(df2)
    assert kf1.loc[1, "hist_increment_mean"] == 60.0
    assert kf2.loc[1, "hist_increment_mean"] == 50.0


def test_model_knowledge_subset():
    assert set(MODEL_KNOWLEDGE_FEATURES).issubset(set(KNOWLEDGE_FEATURES))


def test_rag_safety_filters():
    with tempfile.TemporaryDirectory() as td:
        td = Path(td)
        (td / "method.md").write_text(
            "Methodology note about the halftime boundary.\n\n"
            "The halftime boundary uses period labels from snapshots, never 50 percent progress alone.")
        (td / "results.md").write_text(
            "Results note for game 999.\n\n"
            "Game 999 actual second half peak was 190 points and the increment was 90.")
        db = str(td / "kb.db")
        build_knowledge_base(db, docs=[td / "method.md", td / "results.md"])
        # default: methodology only
        res = retrieve(db, "halftime boundary", allow_results=False)
        assert res and all(r["kind"] == "methodology" for r in res)
        # results content is not visible unless allowed
        assert retrieve(db, "actual second half peak 190", allow_results=False) == []
        res2 = retrieve(db, "actual second half peak 190", allow_results=True)
        assert res2 and any("999" in r["content"] for r in res2)
        # exclude target game id
        res3 = retrieve(db, "actual second half peak 190", allow_results=True, exclude_game_id="999")
        assert all("999" not in r["content"] for r in res3)
        # time filter
        res4 = retrieve(db, "halftime boundary", max_created_before="2026-12-23T00:00:00Z")
        assert res4 == []
        res5 = retrieve(db, "halftime boundary", max_created_before="2026-12-25T00:00:00Z")
        assert res5


def test_retrieve_comparables_prior_only():
    from ml.second_half_peak.knowledge import retrieve_comparables
    df = _frame()
    res = retrieve_comparables(df, "B", k=10)
    # B starts at 02:00. Only A ended before 02:00. C ends at 04:00.
    assert res["n_eligible_prior_games"] == 1
    assert [c["game_id"] for c in res["comparables"]] == ["A"]
    res_d = retrieve_comparables(df, "D", k=10)
    assert res_d["n_eligible_prior_games"] == 3
    assert set(c["game_id"] for c in res_d["comparables"]) == {"A", "B", "C"}


def test_retrieve_comparables_does_not_use_own_or_future_outcome():
    from ml.second_half_peak.knowledge import retrieve_comparables
    df = _frame()
    r1 = retrieve_comparables(df, "B", k=5)
    df2 = df.copy()
    df2.loc[1, "second_half_peak_increment"] = 999.0  # B own outcome
    df2.loc[2, "second_half_peak_increment"] = 888.0  # C future outcome
    r2 = retrieve_comparables(df2, "B", k=5)
    assert [c["game_id"] for c in r1["comparables"]] == [c["game_id"] for c in r2["comparables"]]
    assert r1["comparables"][0]["second_half_peak_increment"] == 60.0
    assert r2["comparables"][0]["second_half_peak_increment"] == 60.0
    assert all(c["game_id"] != "B" for c in r1["comparables"])
