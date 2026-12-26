import json
import os
import sys
import tempfile

sys.path.insert(0, "/home/ubuntu/blm-opp-research")

from blm_v4.opportunity_lifecycle.manager import OpportunityLifecycleManager, TransitionError
from blm_v4.opportunity_lifecycle.states import State
from blm_v4.opportunity_lifecycle.rules import default_rules, rules_v2

FULL_EV = {
    "progress_pct": 80.0,
    "market_age_sec": 2.0,
    "p_drop": 0.80,
    "line": 220.0,
    "fair_total": 215.0,
    "ev": 0.08,
    "under_odds": 1.85,
    "pace_gap": 1.5,
    "line_delta_1": 0.0,
    "line_vol_5": 0.7,
    "prediction_uncertainty": 0.10,
}


def new_mgr(**kw):
    return OpportunityLifecycleManager(**kw)


def test_v1_default_flow_still_works():
    m = new_mgr()
    c = m.create_candidate(
        "g1", "UNDER", {"progress_pct": 80, "pace_gap": -1.0, "line": 220, "fair_total": 215, "line_delta_1": 0}
    )
    assert c.state == "CANDIDATE"
    ev = m.evaluate(c.candidate_id, default_rules())
    assert ev["decision"] in ("CONFIRM", "WAIT", "REJECT")


def test_candidate_record_fields():
    m = new_mgr()
    c = m.create_candidate(
        "g1",
        "UNDER",
        dict(FULL_EV),
        detection_ts="2026-12-01T10:00:00Z",
        market_line=220.0,
        odds=1.85,
        progress_pct=80.0,
        prediction=0.80,
        supporting_signals=["p_drop", "pace", "edge"],
        model_version="v2",
        creation_reason="test",
    )
    assert c.detection_ts == "2026-12-01T10:00:00Z"
    assert c.market_line == 220.0 and c.odds == 1.85
    assert c.model_version == "v2" and c.creation_reason == "test"
    assert c.supporting_signals == ["p_drop", "pace", "edge"]


def test_duplicate_active_candidate_blocked():
    m = new_mgr()
    m.create_candidate("g1", "UNDER", dict(FULL_EV))
    try:
        m.create_candidate("g1", "UNDER", dict(FULL_EV))
        assert False
    except TransitionError:
        pass


def test_duplicate_after_entered_blocked():
    m = new_mgr()
    c = m.create_candidate("g1", "UNDER", dict(FULL_EV), now="2026-12-01T10:00:00Z")
    m.transition(c.candidate_id, State.CONFIRMED, "ok", now="2026-12-01T10:00:01Z")
    m.record_submission(c.candidate_id, accepted=True, bookmaker_ref="b1", now="2026-12-01T10:00:02Z")
    assert m.get(c.candidate_id).state == "ENTERED"
    try:
        m.create_candidate("g1", "UNDER", dict(FULL_EV), now="2026-12-01T10:00:03Z")
        assert False
    except TransitionError:
        pass


def test_illegal_transition():
    m = new_mgr()
    c = m.create_candidate("g2", "UNDER", dict(FULL_EV))
    try:
        m.transition(c.candidate_id, State.ENTERED, "skip")
        assert False
    except TransitionError:
        pass


def test_no_single_signal_confirms():
    rules = rules_v2()
    m = new_mgr()
    for key in [
        "progress_pct",
        "market_age_sec",
        "p_drop",
        "line",
        "fair_total",
        "ev",
        "under_odds",
        "pace_gap",
        "line_delta_1",
        "line_vol_5",
        "prediction_uncertainty",
    ]:
        ev = dict(FULL_EV)
        if key in ("line", "fair_total"):
            ev[key] = None
        elif key == "line_delta_1":
            ev[key] = 50.0
        elif key == "line_vol_5":
            ev[key] = 99.0
        elif key == "market_age_sec":
            ev[key] = 999.0
        elif key == "pace_gap":
            ev[key] = -1.0
        elif key == "ev":
            ev[key] = -0.5
        elif key == "prediction_uncertainty":
            ev[key] = 0.99
        elif key == "under_odds":
            ev[key] = 0.5
        else:
            ev[key] = 0.0 if key == "p_drop" else 0.0
        c = m.create_candidate(f"g_fail_{key}", "UNDER", ev)
        r = m.evaluate(c.candidate_id, rules)
        assert r["decision"] == "REJECT", f"{key} alone should block confirmation: {r}"


def test_revalidation_failure_rejects():
    m = new_mgr()
    c = m.create_candidate("g3", "UNDER", dict(FULL_EV), now="2026-12-01T10:00:00Z")
    m.transition(c.candidate_id, State.CONFIRMED, "all passed", now="2026-12-01T10:00:01Z")
    ev = m.revalidate_before_submission(
        c.candidate_id, rules_v2(), evidence={"p_drop": 0.1}, now="2026-12-01T10:00:02Z"
    )
    assert ev["passed"] is False
    assert m.get(c.candidate_id).state == "REJECTED"


def test_submission_rejected_does_not_enter():
    m = new_mgr()
    c = m.create_candidate("g4", "UNDER", dict(FULL_EV), now="2026-12-01T10:00:00Z")
    m.transition(c.candidate_id, State.CONFIRMED, "all passed", now="2026-12-01T10:00:01Z")
    m.record_submission(c.candidate_id, accepted=False, now="2026-12-01T10:00:02Z")
    cand = m.get(c.candidate_id)
    assert cand.state == "CONFIRMED"
    assert len(cand.submissions) == 1 and cand.submissions[0]["accepted"] is False
    # can retry once and get accepted
    m.record_submission(c.candidate_id, accepted=True, bookmaker_ref="ok", now="2026-12-01T10:00:03Z")
    assert m.get(c.candidate_id).state == "ENTERED"


def test_settlement_requires_entered_and_preserves_state():
    m = new_mgr()
    c = m.create_candidate("g5", "UNDER", dict(FULL_EV), now="2026-12-01T10:00:00Z")
    m.transition(c.candidate_id, State.CONFIRMED, "ok", now="2026-12-01T10:00:01Z")
    try:
        m.record_settlement(c.candidate_id, "WIN", payout=1.85)
        assert False
    except TransitionError:
        pass
    m.record_submission(c.candidate_id, accepted=True, bookmaker_ref="b", now="2026-12-01T10:00:02Z")
    m.record_settlement(c.candidate_id, "WIN", payout=1.85, now="2026-12-01T11:00:00Z")
    cand = m.get(c.candidate_id)
    assert cand.state == "ENTERED" and cand.settlement["outcome"] == "WIN"


def test_expiry_due():
    m = new_mgr()
    c = m.create_candidate(
        "g6", "UNDER", dict(FULL_EV), expires_at="2026-12-01T10:10:00Z", now="2026-12-01T10:00:00Z"
    )
    assert m.expire_due(now="2026-12-01T10:05:00Z") == []
    expired = m.expire_due(now="2026-12-01T10:11:00Z")
    assert len(expired) == 1 and m.get(c.candidate_id).state == "EXPIRED"


def test_submission_blocked_after_expiry():
    m = new_mgr()
    c = m.create_candidate(
        "g7", "UNDER", dict(FULL_EV), expires_at="2026-12-01T10:10:00Z", now="2026-12-01T10:00:00Z"
    )
    m.transition(c.candidate_id, State.CONFIRMED, "ok", now="2026-12-01T10:00:01Z")
    try:
        m.record_submission(c.candidate_id, accepted=True, now="2026-12-01T10:11:00Z")
        assert False
    except TransitionError:
        pass
    assert m.get(c.candidate_id).state == "EXPIRED"


def test_history_and_audit_log():
    fd, path = tempfile.mkstemp(suffix=".jsonl")
    os.close(fd)
    try:
        m = new_mgr(audit_path=path)
        c = m.create_candidate("g8", "UNDER", dict(FULL_EV), now="2026-12-01T10:00:00Z")
        m.update_evidence(c.candidate_id, {"x": 1}, now="2026-12-01T10:00:01Z")
        cand = m.get(c.candidate_id)
        assert len(cand.history) == 2
        assert cand.evidence["x"] == 1
        lines = [json.loads(l) for l in open(path)]
        assert any(e["type"] == "create" for e in lines)
        assert any(e["type"] == "evidence" for e in lines)
    finally:
        os.remove(path)


def test_revalidation_passes_and_enters():
    m = new_mgr()
    c = m.create_candidate("g9", "UNDER", dict(FULL_EV), now="2026-12-01T10:00:00Z")
    m.transition(c.candidate_id, State.CONFIRMED, "ok", now="2026-12-01T10:00:01Z")
    ev = m.revalidate_before_submission(c.candidate_id, rules_v2(), now="2026-12-01T10:00:02Z")
    assert ev["passed"] is True
    m.record_submission(c.candidate_id, accepted=True, bookmaker_ref="ok", now="2026-12-01T10:00:03Z")
    assert m.get(c.candidate_id).state == "ENTERED"
