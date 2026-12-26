from __future__ import annotations
from dataclasses import dataclass, field, asdict
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, Optional
from collections import defaultdict
import json, os, uuid

from .states import State, ALLOWED, TERMINAL


class TransitionError(ValueError):
    pass


@dataclass
class Candidate:
    candidate_id: str
    game_id: str
    direction: str  # UNDER/OVER
    created_at: str
    state: str
    detection_ts: Optional[str] = None
    market_line: Optional[float] = None
    odds: Optional[float] = None
    progress_pct: Optional[float] = None
    prediction: Optional[float] = None
    supporting_signals: List[str] = field(default_factory=list)
    model_version: Optional[str] = None
    creation_reason: Optional[str] = None
    evidence: Dict[str, Any] = field(default_factory=dict)
    history: List[Dict[str, Any]] = field(default_factory=list)
    submissions: List[Dict[str, Any]] = field(default_factory=list)
    settlement: Optional[Dict[str, Any]] = None
    expires_at: Optional[str] = None
    reason: Optional[str] = None

    def to_dict(self):
        return asdict(self)


class OpportunityLifecycleManager:
    """Research-only lifecycle manager. No production side effects.

    V2 improves the V1 manager:
      - full candidate record at creation (detection timestamp, line, odds,
        progress, prediction, signals, model version, reason);
      - explicit revalidation immediately before submission;
      - submission attempts are recorded separately from bookmaker acceptance;
      - ENTERED only records an accepted submission;
      - settlement is recorded on an ENTERED opportunity without changing its
        lifecycle state;
      - duplicate entries for the same game+direction are blocked;
      - deterministic clock injection for historical replay;
      - every transition and event is timestamped and logged to JSONL.
    Stores candidate history in a JSONL audit log when audit_path is set.
    """

    def __init__(self, audit_path: Optional[str] = None):
        self.audit_path = audit_path
        self._candidates: Dict[str, Candidate] = {}

    def _now(self, now: Optional[str] = None) -> str:
        if now:
            return str(now)
        return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")

    def _log(self, event: Dict[str, Any]) -> None:
        if not self.audit_path:
            return
        os.makedirs(os.path.dirname(self.audit_path), exist_ok=True)
        with open(self.audit_path, "a") as f:
            f.write(json.dumps(event, ensure_ascii=True, default=str) + "\n")

    def create_candidate(
        self,
        game_id: str,
        direction: str,
        evidence: Optional[Dict[str, Any]] = None,
        expires_at: Optional[str] = None,
        candidate_id: Optional[str] = None,
        detection_ts: Optional[str] = None,
        market_line: Optional[float] = None,
        odds: Optional[float] = None,
        progress_pct: Optional[float] = None,
        prediction: Optional[float] = None,
        supporting_signals: Optional[List[str]] = None,
        model_version: Optional[str] = None,
        creation_reason: Optional[str] = None,
        now: Optional[str] = None,
    ) -> Candidate:
        evidence = dict(evidence or {})
        # Block duplicates for the same game+direction while active or already entered.
        for c in self._candidates.values():
            same_key = c.game_id == game_id and c.direction == direction
            if same_key and (State(c.state) not in TERMINAL or State(c.state) == State.ENTERED):
                raise TransitionError(
                    f"active or entered candidate exists for {game_id} {direction}: {c.candidate_id}"
                )
        cid = candidate_id or str(uuid.uuid4())
        if cid in self._candidates:
            raise TransitionError(f"candidate_id already exists: {cid}")
        ts = self._now(now)
        det = detection_ts or ts
        cand = Candidate(
            candidate_id=cid,
            game_id=game_id,
            direction=direction,
            created_at=ts,
            state=State.CANDIDATE.value,
            detection_ts=det,
            market_line=market_line,
            odds=odds,
            progress_pct=progress_pct,
            prediction=prediction,
            supporting_signals=list(supporting_signals or []),
            model_version=model_version,
            creation_reason=creation_reason,
            evidence=evidence,
            expires_at=expires_at,
            history=[
                {
                    "ts": ts,
                    "from": None,
                    "to": State.CANDIDATE.value,
                    "reason": creation_reason or "created",
                    "evidence": dict(evidence),
                }
            ],
        )
        self._candidates[cid] = cand
        self._log({"type": "create", "candidate": cand.to_dict()})
        return cand

    def get(self, candidate_id: str) -> Candidate:
        if candidate_id not in self._candidates:
            raise KeyError(candidate_id)
        return self._candidates[candidate_id]

    def _is_expired(self, cand: Candidate, now: Optional[str]) -> bool:
        if not cand.expires_at:
            return False
        return self._now(now) > str(cand.expires_at)

    def _force_state(self, cand: Candidate, new_state: State, reason: str, evidence=None, now=None):
        ts = self._now(now)
        cur = cand.state
        cand.history.append(
            {"ts": ts, "from": cur, "to": new_state.value, "reason": reason, "evidence": dict(evidence or {})}
        )
        cand.state = new_state.value
        cand.reason = reason
        self._log(
            {
                "type": "transition",
                "candidate_id": cand.candidate_id,
                "from": cur,
                "to": new_state.value,
                "reason": reason,
                "evidence": evidence or {},
                "ts": ts,
            }
        )

    def transition(
        self,
        candidate_id: str,
        new_state: State,
        reason: str,
        evidence: Optional[Dict[str, Any]] = None,
        now: Optional[str] = None,
    ) -> Candidate:
        cand = self.get(candidate_id)
        cur = State(cand.state)
        if new_state not in ALLOWED[cur]:
            raise TransitionError(f"illegal transition {cur.value} -> {new_state.value}")
        if cand.expires_at and new_state in (State.CONFIRMED, State.ENTERED):
            if self._is_expired(cand, now):
                self._force_state(cand, State.EXPIRED, "expired_before_transition", evidence, now=now)
                raise TransitionError("candidate expired")
        ts = self._now(now)
        if evidence:
            cand.evidence.update(evidence)
        cand.history.append(
            {
                "ts": ts,
                "from": cur.value,
                "to": new_state.value,
                "reason": reason,
                "evidence": dict(evidence or {}),
            }
        )
        cand.state = new_state.value
        cand.reason = reason
        self._log(
            {
                "type": "transition",
                "candidate_id": cand.candidate_id,
                "from": cur.value,
                "to": new_state.value,
                "reason": reason,
                "evidence": evidence or {},
                "ts": now or ts,
            }
        )
        return cand

    def update_evidence(
        self, candidate_id: str, evidence: Dict[str, Any], now: Optional[str] = None
    ) -> Candidate:
        cand = self.get(candidate_id)
        if State(cand.state) in TERMINAL:
            raise TransitionError("candidate is terminal")
        cand.evidence.update(evidence)
        ts = self._now(now)
        cand.history.append(
            {
                "ts": ts,
                "from": cand.state,
                "to": cand.state,
                "reason": "evidence_update",
                "evidence": dict(evidence),
            }
        )
        self._log(
            {"type": "evidence", "candidate_id": cand.candidate_id, "evidence": evidence, "ts": ts}
        )
        return cand

    def evaluate(
        self,
        candidate_id: str,
        rules: List[Callable[[Candidate], Dict[str, Any]]],
        now: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Evaluate confirmation rules without auto-transitioning."""
        cand = self.get(candidate_id)
        if State(cand.state) in TERMINAL:
            return {"decision": "NONE", "reason": "terminal", "results": []}
        if self._is_expired(cand, now):
            self._force_state(cand, State.EXPIRED, "expired_during_evaluation", now=now)
            return {"decision": "EXPIRED", "reason": "entry_window_passed", "results": []}
        results = [r(cand) for r in rules]
        mandatory = [r for r in results if r.get("mandatory", True)]
        all_mandatory_passed = all(r.get("passed") for r in mandatory) if mandatory else False
        any_mandatory_failed = any(not r.get("passed") for r in mandatory)
        if any_mandatory_failed:
            decision = "REJECT"
        elif all_mandatory_passed and mandatory:
            decision = "CONFIRM"
        else:
            decision = "WAIT"
        return {
            "decision": decision,
            "results": results,
            "all_mandatory_passed": all_mandatory_passed,
            "failed_mandatory": [r["name"] for r in mandatory if not r.get("passed")],
        }

    def revalidate_before_submission(
        self,
        candidate_id: str,
        rules: List[Callable[[Candidate], Dict[str, Any]]],
        evidence: Optional[Dict[str, Any]] = None,
        now: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Re-check all mandatory rules immediately before a submission attempt.

        Returns a dict with `passed` and the evaluation detail. A failed
        revalidation rejects the candidate and marks it terminal.
        """
        cand = self.get(candidate_id)
        if State(cand.state) != State.CONFIRMED:
            raise TransitionError(
                f"revalidation requires CONFIRMED candidate, got {cand.state}"
            )
        if self._is_expired(cand, now):
            self._force_state(cand, State.EXPIRED, "expired_before_revalidation", evidence, now=now)
            return {"passed": False, "decision": "EXPIRED", "reason": "entry_window_passed", "results": []}
        if evidence:
            cand.evidence.update(evidence)
        ev = self.evaluate(candidate_id, rules, now=now)
        self._log(
            {
                "type": "revalidation",
                "candidate_id": cand.candidate_id,
                "passed": ev["decision"] == "CONFIRM",
                "decision": ev["decision"],
                "failed_mandatory": ev.get("failed_mandatory", []),
                "ts": self._now(now),
            }
        )
        if ev["decision"] != "CONFIRM":
            self.transition(
                candidate_id,
                State.REJECTED,
                "pre_submission_revalidation_failed",
                evidence={"failed_rules": ev.get("failed_mandatory", []), **(evidence or {})},
                now=now,
            )
            ev["passed"] = False
            return ev
        ev["passed"] = True
        return ev

    def record_submission(
        self,
        candidate_id: str,
        accepted: bool,
        bookmaker_ref: Optional[str] = None,
        price: Optional[float] = None,
        stake: Optional[float] = None,
        evidence: Optional[Dict[str, Any]] = None,
        now: Optional[str] = None,
    ) -> Candidate:
        """Record a submission attempt and, only if accepted, enter.

        A submission attempt is not an entry. ENTERED means the bookmaker
        accepted the submission.
        """
        cand = self.get(candidate_id)
        if State(cand.state) != State.CONFIRMED:
            raise TransitionError(
                f"submission requires CONFIRMED candidate, got {cand.state}"
            )
        if self._is_expired(cand, now):
            self._force_state(cand, State.EXPIRED, "expired_before_submission", evidence, now=now)
            raise TransitionError("candidate expired before submission")
        ts = self._now(now)
        attempt = {
            "ts": ts,
            "accepted": bool(accepted),
            "bookmaker_ref": bookmaker_ref,
            "price": price,
            "stake": stake,
            "evidence": dict(evidence or {}),
        }
        cand.submissions.append(attempt)
        self._log(
            {
                "type": "submission_attempt",
                "candidate_id": cand.candidate_id,
                "accepted": bool(accepted),
                "bookmaker_ref": bookmaker_ref,
                "price": price,
                "stake": stake,
                "evidence": evidence or {},
                "ts": ts,
            }
        )
        if accepted:
            return self.transition(
                candidate_id,
                State.ENTERED,
                "bookmaker_accepted",
                evidence={
                    "bookmaker_ref": bookmaker_ref,
                    "price": price,
                    "stake": stake,
                    **(evidence or {}),
                },
                now=now,
            )
        self._log(
            {
                "type": "submission_rejected",
                "candidate_id": cand.candidate_id,
                "ts": ts,
            }
        )
        return cand

    def record_settlement(
        self,
        candidate_id: str,
        outcome: str,
        payout: Optional[float] = None,
        evidence: Optional[Dict[str, Any]] = None,
        now: Optional[str] = None,
    ) -> Candidate:
        """Record settlement for an ENTERED opportunity (does not change lifecycle state)."""
        cand = self.get(candidate_id)
        if State(cand.state) != State.ENTERED:
            raise TransitionError(
                f"settlement requires ENTERED candidate, got {cand.state}"
            )
        ts = self._now(now)
        cand.settlement = {
            "ts": ts,
            "outcome": outcome,
            "payout": payout,
            "evidence": dict(evidence or {}),
        }
        self._log(
            {
                "type": "settlement",
                "candidate_id": cand.candidate_id,
                "outcome": outcome,
                "payout": payout,
                "evidence": evidence or {},
                "ts": ts,
            }
        )
        return cand

    def expire_due(self, now: Optional[str] = None) -> List[Candidate]:
        expired = []
        for cand in list(self._candidates.values()):
            if State(cand.state) in TERMINAL:
                continue
            if self._is_expired(cand, now):
                self._force_state(cand, State.EXPIRED, "entry_window_passed", now=now)
                expired.append(cand)
        return expired

    def active_candidates(self, game_id: Optional[str] = None):
        out = []
        for c in self._candidates.values():
            if State(c.state) in TERMINAL:
                continue
            if game_id and c.game_id != game_id:
                continue
            out.append(c)
        return out

    def summary(self):
        by = defaultdict(int)
        for c in self._candidates.values():
            by[c.state] += 1
        return dict(by)
