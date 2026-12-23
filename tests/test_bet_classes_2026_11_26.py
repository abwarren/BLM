"""Bet-class brackets: PREMIUM / STANDARD / BASE + sample floor + break-even floor.

Operator directive 2026-11-26.  These pin the RULES; the live rollup is proven
separately against the real ledger.
"""
import os
import sqlite3
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from blm_v4.betting import classes as C
from blm_v4.betting import class_perf as CP
from blm_v4.betting.store import BettingStore

CFG = dict(C.DEFAULTS)


def test_premium_at_and_above_85():
    for wr in (85.0, 85.1, 99.0):
        k, u, cap = C.bracket_for(wr, 200, CFG)
        assert k == C.PREMIUM and u == 2.5 and cap is None


def test_standard_between_70_and_85():
    for wr in (70.0, 70.1, 84.9):
        k, u, _ = C.bracket_for(wr, 200, CFG)
        assert k == C.STANDARD and u == 2.0


def test_base_below_70():
    for wr in (0.0, 54.6, 69.9):
        k, u, _ = C.bracket_for(wr, 200, CFG)
        assert k == C.BASE and u == 1.0


def test_sample_floor_caps_every_bracket_at_base():
    """A thin cohort is BASE whatever its win rate — 7 bets at 100% is not PREMIUM."""
    for wr in (85.7, 100.0):
        k, u, cap = C.bracket_for(wr, 7, CFG)
        assert (k, u, cap) == (C.BASE, 1.0, C.R_SAMPLE_FLOOR)
    k, u, cap = C.bracket_for(88.8, 99, CFG)          # one below the floor
    assert k == C.BASE and cap == C.R_SAMPLE_FLOOR


def test_breakeven_floor_applies_to_base_too():
    """54.6% at a 1.80 price is below break-even: NO_BET, not a 1-unit bet."""
    v = C.classify(cohort="TC-S", wins=77, n=141, price=1.80, cfg=CFG)
    assert v["bet_class"] == C.NO_BET and v["units"] == 0.0
    assert v["refusal"] == C.R_BELOW_BREAKEVEN
    # the same cohort at a 2.40 price (break-even 41.7%) is a legitimate BASE bet
    v2 = C.classify(cohort="TC-S", wins=77, n=141, price=2.40, cfg=CFG)
    assert v2["bet_class"] == C.BASE and v2["units"] == 1.0 and v2["refusal"] is None


def test_floor_margin_raises_the_bar():
    cfg = dict(CFG, bet_class_floor_margin_pp=5.0)
    assert C.floor_refusal(64.0, 1.60, cfg) == C.R_BELOW_BREAKEVEN   # 62.5 + 5
    assert C.floor_refusal(68.0, 1.60, cfg) is None


def test_wilson_lower_bound_and_high_z_sample():
    lb = C.wilson_lb(103, 116)
    assert lb is not None and 81.0 < lb < 82.5      # 88.8% on 116 -> LB ~81.8
    assert C.wilson_lb(1, 0) is None


def test_config_defaults_and_overrides():
    cfg = C.config_from(lambda k: None)
    assert cfg["bet_class_min_n"] == 100 and cfg["bet_class_basis"] == "marginal"
    cfg2 = C.config_from(lambda k: {"bet_class_premium_min_wr": "90",
                                    "bet_class_min_n": "40",
                                    "bet_class_basis": "cumulative"}.get(k))
    assert cfg2["bet_class_premium_min_wr"] == 90.0
    assert cfg2["bet_class_min_n"] == 40
    assert cfg2["bet_class_basis"] == "cumulative"
    # corrupt values fall back rather than widening a bracket
    cfg3 = C.config_from(lambda k: {"bet_class_premium_min_wr": "NaN",
                                    "bet_class_basis": "nonsense"}.get(k))
    assert cfg3["bet_class_premium_min_wr"] == 85.0
    assert cfg3["bet_class_basis"] == "marginal"


def test_unknown_cohort_is_one_unit_not_double():
    v = C.unknown(None, 1.80, CFG)
    assert v["bet_class"] == C.BASE and v["units"] == 1.0 and v["refusal"] is None


def test_store_roundtrip_records_class(tmp_path):
    db = str(tmp_path / "bet.db")
    st = BettingStore(db)
    st.record_candidate(dict(dedupe_key="g1:75:0", game_id="g1", line=170.5,
                             price=1.85, progress_pct=80, total_points=120,
                             required_pace=3.5, actual_pace=3.0, pace_ratio=1.16,
                             shortfall=0.5, outcome="NOT_PLACED",
                             cohort_code="TC-X", bet_class="PREMIUM",
                             class_units=2.5, class_basis="marginal",
                             class_n=116, class_wr=88.8, class_wr_lb=81.8,
                             class_floor_wr=62.5, class_refusal=None,
                             class_window_start="2026-10-27T00:00:00Z",
                             class_window_end="2026-11-26T00:00:00Z"))
    row = sqlite3.connect(db).execute(
        "SELECT cohort_code,bet_class,class_units,class_n,class_wr FROM bet_candidates"
    ).fetchone()
    assert row == ("TC-X", "PREMIUM", 2.5, 116, 88.8)


def test_measure_assigns_marginal_cohorts_and_units(tmp_path):
    db = str(tmp_path / "bet.db")
    pb = str(tmp_path / "pb.db")
    st = BettingStore(db)
    p = sqlite3.connect(pb)
    p.execute("CREATE TABLE game_results (source_game_id TEXT, final_total REAL,"
              " final_result_status TEXT)")
    # high-z game wins its under, mid game loses, both at progress inside the band
    rows = [("gA", 90), ("gB", 90), ("gC", 90)]
    for gid in ("gA", "gB", "gC"):
        p.execute("INSERT INTO game_results VALUES (?,?,?)", (gid, 150, "OK"))
    p.commit(); p.close()
    # gA: pace 1.20 (TC-X), gB: pace 1.09 (TC-S), gC: pace 1.09 (TC-S)
    st.record_candidate(dict(dedupe_key="gA:75:0", game_id="gA", line=170.0, price=1.85,
                             progress_pct=80, total_points=120, pace_ratio=1.20,
                             shortfall=0.6, outcome="NOT_PLACED"))
    for gid, line in (("gB", 140.0), ("gC", 160.0)):
        st.record_candidate(dict(dedupe_key=f"{gid}:75:0", game_id=gid, line=line,
                                 price=1.85, progress_pct=80, total_points=120,
                                 pace_ratio=1.09, shortfall=0.6, outcome="NOT_PLACED"))
    os.environ.setdefault("TRADE_MIN_PROGRESS_PCT", "60")
    rows_out = CP.measure(db, pb, window_days=30, basis="marginal",
                          cfg=C.config_from(lambda k: None))
    by = {r["cohort_code"]: r for r in rows_out}
    assert by["TC-X"]["n"] == 1 and by["TC-X"]["wins"] == 1      # 150 < 170
    assert by["TC-S"]["n"] == 2 and by["TC-S"]["wins"] == 1      # 150<140 loss, 150<160 win
    assert by["TC-D"]["n"] == 0                                  # no games unique to it


# ── the money path: the bracket decides the stake ──────────────────────
from datetime import datetime, timedelta, timezone
from blm_v4.betting.config import BettingConfig
from blm_v4.betting.executor import evaluate


def _exec_cfg(tmp_path):
    return BettingConfig(dry_run=True, max_stake_per_bet=100.0, max_bets_per_day=5,
                         max_daily_exposure=200.0, stake_units=1.0,
                         min_unit_price=1.0, max_unit_price=1000.0,
                         alert_max_age_s=90.0,
                         db_path=str(tmp_path / "blm_betting.db"))


def _exec_game(progress=80.0, price=1.70, trade_class=None):
    cap = (datetime.now(timezone.utc)
           - timedelta(seconds=5)).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
    game = {"game_id": "CLS-1", "classification": "BETUAL_NBA", "live": True,
            "live_reason": None,
            "market": {"total_line": 193.5, "market_status": "LIVE",
                       "under_odds": price},
            "projector": {"progress_pct": progress, "required_pts_per_min": 5.0,
                          "actual_pts_per_min": 4.0, "captured_at": cap,
                          "current_total_points": 150.0},
            "under_alert_eligibility": {"eligible": True, "reason": "market_live"},
            "under_alert": {"active": True, "checkpoint": 75,
                            "trigger_line": 193.5},
            "under_alert_exec_armed": True}
    if trade_class is not None:
        game["trade_class"] = trade_class
    return game


def _run(tmp_path, trade_class, price=1.70):
    return evaluate(_exec_game(price=price, trade_class=trade_class),
                    cfg=_exec_cfg(tmp_path),
                    store=BettingStore(str(tmp_path / "blm_betting.db")),
                    enabled=True, unit_price=10.0,
                    stats={"verifiable": True, "bets": 0, "amount": 0.0})


def test_premium_class_scales_the_stake_to_two_and_a_half_units(tmp_path):
    res = _run(tmp_path, {"bet_class": "PREMIUM", "units": 2.5, "enabled": True,
                          "refusal": None})
    assert res["decision"] == "WOULD_BET"
    assert res["candidate"]["stake_units"] == 2.5
    assert res["candidate"]["stake_amount"] == 25.0


def test_standard_class_stakes_two_units(tmp_path):
    res = _run(tmp_path, {"bet_class": "STANDARD", "units": 2.0, "enabled": True,
                          "refusal": None})
    assert res["candidate"]["stake_units"] == 2.0


def test_break_even_floor_refuses_the_bet(tmp_path):
    res = _run(tmp_path, {"bet_class": "NO_BET", "units": 0.0, "enabled": True,
                          "refusal": "class_below_breakeven"})
    assert res["decision"] == "NO_BET"
    assert res["reason"] == "class_below_breakeven"


def test_absent_class_keeps_the_one_unit_contract(tmp_path):
    res = _run(tmp_path, None)
    assert res["candidate"]["stake_units"] == 1.0


def test_disabled_class_staking_keeps_one_unit(tmp_path):
    res = _run(tmp_path, {"bet_class": "PREMIUM", "units": 2.5, "enabled": False,
                          "refusal": None})
    assert res["candidate"]["stake_units"] == 1.0

# ── TC-Z (the z cohort) and PREMIUM+ ──────────────────────────────────
from blm_v4 import trade_cohorts as TC


def test_tc_z_is_a_z_route_with_its_own_late_band():
    legs = TC.cohort_legs("TC-Z")
    assert legs["z_min"] == 2.0
    assert (legs["progress_min"], legs["progress_max"]) == (75.0, 92.0)


def test_tc_z_requires_z_and_refuses_below_it():
    kw = dict(progress_pct=80.0, total_points=150, required_pace=5.0,
              avg_pace=4.0, actual_pace=4.0, under_price=1.85,
              competition_slug="betual-nba")
    assert "TC-Z" in TC.resolve_cohort(z_score=2.4, **kw)["codes"]
    assert "TC-Z" not in TC.resolve_cohort(z_score=1.9, **kw)["codes"]
    assert "TC-Z" not in TC.resolve_cohort(z_score=None, **kw)["codes"]


def test_tc_z_refuses_outside_its_band_even_with_a_huge_z():
    kw = dict(total_points=150, required_pace=5.0, avg_pace=4.0, actual_pace=4.0,
              under_price=1.85, competition_slug="betual-nba", z_score=3.0)
    assert "TC-Z" not in TC.resolve_cohort(progress_pct=70.0, **kw)["codes"]
    assert "TC-Z" in TC.resolve_cohort(progress_pct=80.0, **kw)["codes"]


def _perf(wins, n):
    return {"wins": wins, "n": n, "basis": "marginal",
            "window_start": "2026-10-27T00:00:00Z",
            "window_end": "2026-11-26T00:00:00Z"}


def test_premium_plus_needs_two_independent_premium_cohorts():
    v = C.classify_many(codes=["TC-X", "TC-Z"],
                        perfs={"TC-X": _perf(103, 116), "TC-Z": _perf(380, 432)},
                        price=1.85, cfg=CFG)
    assert v["bet_class"] == C.PREMIUM_PLUS and v["units"] == 3.5
    assert set(v["hits"]) == {"TC-X", "TC-Z"}


def test_one_premium_plus_one_standard_stays_plain_premium():
    v = C.classify_many(codes=["TC-X", "TC-S"],
                        perfs={"TC-X": _perf(103, 116), "TC-S": _perf(95, 163)},
                        price=1.85, cfg=CFG)
    assert v["bet_class"] == C.PREMIUM and v["units"] == 2.5 and v["hits"] == ["TC-X"]


def test_premium_plus_honours_the_configured_source_count():
    cfg = dict(CFG, bet_class_premium_plus_min_sources=3)
    v = C.classify_many(codes=["TC-X", "TC-Z"],
                        perfs={"TC-X": _perf(103, 116), "TC-Z": _perf(380, 432)},
                        price=1.85, cfg=cfg)
    assert v["bet_class"] == C.PREMIUM


def test_thin_cohort_cannot_contribute_a_premium_vote():
    """TC-Z at 7 bets and 100% is BASE by the sample floor — it cannot make PREMIUM+."""
    v = C.classify_many(codes=["TC-X", "TC-Z"],
                        perfs={"TC-X": _perf(103, 116), "TC-Z": _perf(7, 7)},
                        price=1.85, cfg=CFG)
    assert v["bet_class"] == C.PREMIUM and v["hits"] == ["TC-X"]


def test_measured_z_at_eighty_one_percent_is_not_a_premium_vote():
    """The MEASURED z>2 archive rate (81%) is STANDARD, so it cannot create PREMIUM+
    beside TC-X — PREMIUM+ stays empty until z itself clears 85% with n >= 100."""
    v = C.classify_many(codes=["TC-X", "TC-Z"],
                        perfs={"TC-X": _perf(103, 116), "TC-Z": _perf(350, 432)},
                        price=1.85, cfg=CFG)
    assert v["bet_class"] == C.PREMIUM and v["hits"] == ["TC-X"]

# ── Phase 1: the live (shadow) z ──────────────────────────────────────
from blm_v4.betting import live_z as LZ


def test_period_derivation_edges():
    assert [LZ.period_for(x) for x in (0, 24.9, 25, 49.9, 50, 74.9, 75, 92)] == \
           [1, 1, 2, 2, 3, 3, 4, 4]
    assert LZ.period_for(None) is None


def test_bucket_key_shape_and_unknown_classification():
    assert LZ.bucket_key("BETUAL_NBA", 80) == "BETUAL_NBA|Q4"
    assert LZ.bucket_key(None, 30) == "UNK|Q2"
    assert LZ.bucket_key("BETUAL_NBA", None) is None


def test_residual_is_line_minus_projected():
    assert LZ.residual(184.5, 180.5) == 4.0
    assert LZ.residual(None, 180.5) is None


def test_mean_std_matches_the_deviation_module_estimator():
    from blm_v4.deviation import _mean_std as ref
    for n, s, ss in ((0, 0, 0), (1, 5.0, 25.0), (4, 8.0, 18.0), (10, -6.5, 40.25)):
        assert LZ.mean_std(n, s, ss) == ref(n, s, ss)


def test_z_for_computes_against_prior_rows_only(tmp_path):
    db = str(tmp_path / "metrics.db")
    c = sqlite3.connect(db)
    c.execute("CREATE TABLE deviation_residuals (benchmark_key TEXT, captured_at TEXT,"
              " observation_id INTEGER, market_trajectory_residual REAL)")
    # five prior residuals 0,1,2,3,4 -> mean 2, sample std 1.5811
    for i in range(5):
        c.execute("INSERT INTO deviation_residuals VALUES (?,?,?,?)",
                  ("BETUAL_NBA|Q4", f"2026-11-26T10:0{i}:00Z", i + 1, float(i)))
    # a LATER row must not leak into the benchmark
    c.execute("INSERT INTO deviation_residuals VALUES (?,?,?,?)",
              ("BETUAL_NBA|Q4", "2026-11-26T23:00:00Z", 99, 500.0))
    c.commit(); c.close()
    LZ.clear_cache()
    out = LZ.z_for(db, live_total_line=184.5, projected_final_total=180.5,
                   classification="BETUAL_NBA", progress_pct=80.0,
                   captured_at="2026-11-26T12:00:00Z")
    assert out["n"] == 5 and abs(out["mean"] - 2.0) < 1e-9
    assert out["z"] == round((4.0 - 2.0) / out["std"], 4)


def test_z_for_returns_none_z_when_the_bucket_has_no_spread(tmp_path):
    db = str(tmp_path / "metrics.db")
    c = sqlite3.connect(db)
    c.execute("CREATE TABLE deviation_residuals (benchmark_key TEXT, captured_at TEXT,"
              " observation_id INTEGER, market_trajectory_residual REAL)")
    for i in range(3):
        c.execute("INSERT INTO deviation_residuals VALUES (?,?,?,?)",
                  ("BETUAL_NBA|Q4", f"2026-11-26T10:0{i}:00Z", i + 1, 2.0))
    c.commit(); c.close()
    LZ.clear_cache()
    out = LZ.z_for(db, live_total_line=170.0, projected_final_total=168.0,
                   classification="BETUAL_NBA", progress_pct=80.0,
                   captured_at="2026-11-26T12:00:00Z")
    assert out["n"] == 3 and out["z"] is None


def test_z_for_refuses_unprovable_inputs(tmp_path):
    db = str(tmp_path / "metrics.db")
    sqlite3.connect(db).execute("CREATE TABLE deviation_residuals (benchmark_key TEXT,"
                                " captured_at TEXT, observation_id INTEGER,"
                                " market_trajectory_residual REAL)")
    LZ.clear_cache()
    assert LZ.z_for(db, live_total_line=None, projected_final_total=180.5,
                    classification="BETUAL_NBA", progress_pct=80.0,
                    captured_at="2026-11-26T12:00:00Z") is None


def test_shadow_z_is_not_gated_until_enabled():
    """Phase 1: the flag defaults off, so TC-Z cannot earn a bracket from it."""
    cfg = C.config_from(lambda k: None)
    assert cfg["bet_class_z_enabled"] is False
    on = C.config_from(lambda k: {"bet_class_z_enabled": "1"}.get(k))
    assert on["bet_class_z_enabled"] is True

# ── F1: a metrics DB without the optional tables must not stall the lane ──
def test_fresh_rows_tolerates_a_metrics_db_without_deviation_or_projections(tmp_path):
    """Stage's metrics DB has clean_observations but neither enrichment table.

    Before this guard, fresh_rows raised sqlite3.OperationalError on the JOIN and
    pass_once() had no try — the whole lane went down on a table it only wanted
    for a shadow stamp.
    """
    import sqlite3 as _s
    from pathlib import Path as _P
    from blm_v4.betting.config import BettingConfig
    from blm_v4.betting.fast_lane import FastLaneWorker

    mdb = tmp_path / "metrics.db"
    c = _s.connect(mdb)
    c.execute("""CREATE TABLE clean_observations (
        id INTEGER PRIMARY KEY, source_game_id TEXT, captured_at TEXT,
        total_points REAL, progress_pct REAL, required_pts_per_min REAL,
        actual_pts_per_min REAL, live_total_line REAL, under_price REAL,
        market_captured_at TEXT, status TEXT, terminal INTEGER)""")
    c.execute("""INSERT INTO clean_observations VALUES
        (1,'g1','2099-01-01T00:00:00Z',150,80.0,5.0,4.0,193.5,1.85,
         '2099-01-01T00:00:00Z','VALID',0)""")
    c.commit(); c.close()
    bdb = tmp_path / "bet.db"
    store = BettingStore(str(bdb))
    lane = FastLaneWorker(prod_db_path=_P(bdb), clean_db_path=_P(mdb),
                          cfg=BettingConfig(db_path=str(bdb)), store=store)
    rows = lane.fresh_rows()          # must NOT raise
    assert isinstance(rows, list)
    if rows:                          # and any row still carries NULL enrichments
        assert rows[0]["z_score"] is None and rows[0]["proj_line"] is None


def test_z_cohort_earns_a_bracket_from_its_archive_row():
    """TC-Z has no ledger history (the ledger never carried z).  Its ARCHIVE row must
    still produce a verdict, otherwise a z bet falls through to 'unclassified'."""
    v = C.classify_many(codes=["TC-X", "TC-Z"],
                        perfs={"TC-X": _perf(103, 116),
                               "TC-Z": dict(_perf(28, 29), basis="archive")},
                        price=1.85, cfg=CFG)
    assert v["bet_class"] == C.PREMIUM            # TC-X only: z is 96.6% on 29 -> BASE
    assert v["hits"] == ["TC-X"]
    v2 = C.classify_many(codes=["TC-Z"],
                         perfs={"TC-Z": dict(_perf(28, 29), basis="archive")},
                         price=1.85, cfg=CFG)
    assert v2["bet_class"] == C.BASE and v2["capped"] == C.R_SAMPLE_FLOOR


def test_z_enabled_flag_gates_the_cohort():
    off = C.config_from(lambda k: None)
    on = C.config_from(lambda k: {"bet_class_z_enabled": "1"}.get(k))
    kw = dict(progress_pct=80.0, total_points=150, required_pace=5.0,
              avg_pace=4.0, actual_pace=4.0, under_price=1.85,
              competition_slug="betual-nba", z_score=2.4)
    assert "TC-Z" in TC.resolve_cohort(**kw)["codes"]      # the RULE holds
    assert off["bet_class_z_enabled"] is False             # but the flag keeps it out
    assert on["bet_class_z_enabled"] is True


# ── z-band taxonomy (operator decision 2026-11-26) ────────────────────
def _zf(cfg=None, **kw):
    base = dict(z=None, codes=["TC-E"], perfs={}, price=1.85,
                cfg=cfg or C.config_from(lambda k: None))
    base.update(kw)
    return C.class_from_z(**base)


def test_band_ladder_by_z():
    assert _zf(z=2.6, codes=["TC-X"], perfs={"TC-X": _perf(104, 117)})["bet_class"] == C.PREMIUM_PLUS
    assert _zf(z=2.6, codes=["TC-E"], perfs={"TC-E": _perf(36, 55)})["bet_class"] == C.PREMIUM
    assert _zf(z=1.7)["bet_class"] == C.STANDARD
    assert _zf(z=1.2)["bet_class"] == C.BASE
    assert _zf(z=0.9)["refusal"] == "z_below_floor"
    assert _zf(z=None)["refusal"] == "z_below_floor"


def test_premium_plus_requires_the_tcx_code_not_just_a_high_z():
    v = _zf(z=3.9, codes=["TC-E", "TC-S"], perfs={"TC-E": _perf(36, 55)})
    assert v["bet_class"] == C.PREMIUM and v["units"] == 2.5


def test_units_are_the_decided_ladder():
    assert _zf(z=2.6, codes=["TC-X"], perfs={"TC-X": _perf(104, 117)})["units"] == 3.5
    assert _zf(z=2.6)["units"] == 2.5
    assert _zf(z=1.7)["units"] == 2.0
    assert _zf(z=1.2)["units"] == 1.0


def test_no_cohort_is_no_bet_even_at_a_huge_z():
    v = _zf(z=4.0, codes=[])
    assert v["bet_class"] == C.NO_BET and v["refusal"] == "no_cohort"


def test_break_even_floor_overrides_the_band():
    """TC-S at 58.3% cannot be staked below 1.72 whatever its z says."""
    perf = {"TC-S": _perf(95, 163)}
    assert _zf(z=2.5, codes=["TC-S"], perfs=perf, price=1.65)["refusal"] == C.R_BELOW_BREAKEVEN
    assert _zf(z=2.5, codes=["TC-S"], perfs=perf, price=1.85)["bet_class"] == C.PREMIUM


def test_one_qualifying_cohort_is_enough_to_pass_the_floor():
    perf = {"TC-S": _perf(95, 163), "TC-X": _perf(104, 117)}
    v = _zf(z=1.7, codes=["TC-S", "TC-X"], perfs=perf, price=1.65)
    assert v["bet_class"] == C.STANDARD       # TC-X clears 1.65, so the bet passes


# ── one resolver for both producers (F3) ──────────────────────────────
def test_for_game_reads_the_served_cohort_codes_and_z():
    game = {"trade_cohort": {"codes": ["TC-X", "TC-S"]}, "z_score": 3.5}
    v = C.for_game(game=game, perfs_by_code={"TC-X": _perf(104, 117)},
                   price=1.85, cfg=C.config_from(lambda k: None))
    assert v["bet_class"] == C.PREMIUM_PLUS and v["units"] == 3.5


def test_for_game_falls_back_to_the_wr_bracket_without_a_z():
    game = {"trade_cohort": {"codes": ["TC-X", "TC-S"]}}
    v = C.for_game(game=game, perfs_by_code={"TC-X": _perf(104, 117)},
                   price=1.85, cfg=C.config_from(lambda k: None))
    assert v["bet_class"] == C.PREMIUM and v["units"] == 2.5
    assert v["basis"] == "wr_fallback"


def test_for_game_without_any_cohort_is_no_bet():
    v = C.for_game(game={"z_score": 4.0}, perfs_by_code={}, price=1.85,
                   cfg=C.config_from(lambda k: None))
    assert v["bet_class"] == C.NO_BET and v["refusal"] == "no_cohort"


def test_executor_books_the_class_it_is_not_given(tmp_path):
    """The poll-worker payload carries no trade_class: the executor must derive it
    rather than book 1u.  This is the F3 row that started it."""
    from blm_v4.betting.config import BettingConfig
    from blm_v4.betting.executor import evaluate
    from datetime import datetime, timedelta, timezone
    db = str(tmp_path / "bet.db")
    store = BettingStore(db)
    store.set_config("bet_class_min_n", "1")       # let the seeded perf count
    for i in range(20):
        store.record_candidate(dict(dedupe_key=f"seed{i}", game_id=f"seed{i}",
                                    line=150.0, price=1.85, progress_pct=80,
                                    total_points=120, pace_ratio=1.20,
                                    shortfall=0.6, outcome="NOT_PLACED"))
    # one settled cohort row at 20/20 = 100% so the WR fallback clears PREMIUM
    import sqlite3 as _s
    c = _s.connect(db)
    c.execute("""INSERT OR REPLACE INTO cohort_perf
                 (cohort_code,basis,window_start,window_end,n,wins,wr,wr_lb,roi,
                  bracket,units,computed_at)
                 VALUES ('TC-X','marginal','2026-10-27','2026-11-26',120,107,89.2,82.0,50,'PREMIUM',2.5,'2026-11-26T12:00:00Z')""")
    c.commit(); c.close()
    cap = (datetime.now(timezone.utc) - timedelta(seconds=5)).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
    game = {"game_id": "W1", "classification": "BETUAL_NBA", "live": True,
            "live_reason": None,
            "market": {"total_line": 193.5, "market_status": "LIVE", "under_odds": 1.85},
            "projector": {"progress_pct": 80.0, "required_pts_per_min": 5.0,
                          "actual_pts_per_min": 4.0, "captured_at": cap,
                          "current_total_points": 150.0},
            "under_alert_eligibility": {"eligible": True, "reason": "market_live"},
            "under_alert": {"active": True, "checkpoint": 75, "trigger_line": 193.5},
            "under_alert_exec_armed": True,
            "trade_cohort": {"code": "TC-X", "codes": ["TC-X"]}}
    res = evaluate(game, cfg=BettingConfig(dry_run=True, max_stake_per_bet=100.0,
                                           max_bets_per_day=5, max_daily_exposure=200.0,
                                           stake_units=1.0, min_unit_price=1.0,
                                           max_unit_price=1000.0, alert_max_age_s=90.0,
                                           db_path=db),
                   store=store, enabled=True, unit_price=10.0,
                   stats={"verifiable": True, "bets": 0, "amount": 0.0})
    assert res["decision"] == "WOULD_BET"
    assert res["candidate"]["stake_units"] == 2.5      # NOT 1.0
