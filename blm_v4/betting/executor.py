"""The auto-betting EXECUTOR — the single decision authority.

Evaluates the directive's ten conditions IN ORDER and returns an
explicit, auditable decision.  Every refusal names its reason; every
acceptance carries the full stake calculation.  The fail-safe rule (§9)
governs everything: when any input is missing, stale, unverifiable or
ambiguous → NO BET.

The executor NEVER touches the alert logic: it CONSUMES the production
``under_alert.active`` verdict (and its eligibility reason) verbatim from
the /api/v4/live payload — the same authority the dashboard renders.  No
fingerprint (C1..C6/R2) can create a bet; they are recorded in the audit
log as context only.  R1 does not exist anywhere in this layer.

Ordering matters: cheap, unambiguous refusals come first; the idempotent
claim (condition 10) runs only after everything else passed, so a
refused opportunity never occupies a slot.  Exactly-once is enforced by
the store's UNIQUE idempotency key, not by hope.
"""
from __future__ import annotations

import math
import hashlib
from datetime import datetime, timezone
from typing import Any, Optional

from blm_v4.betting.config import BettingConfig
from blm_v4.betting.provider import (
    DryRunProvider,
    ProviderAmbiguous,
    ProviderUnavailable,
)
from blm_v4.betting.account_guard import verify_account
from blm_v4.betting import identity_watch
from blm_v4.betting import revalidate as _reval
from blm_v4.betting.store import BettingStore
from blm_v4.betting import command as _command
from blm_v4.betting import ladder as _ladder
from blm_v4.betting import settlement as _settlement
from blm_v4.betting import stake as _stake
from blm_v4.trade_window import (EXEC_MIN_PROGRESS_PCT,
                                 execution_window_reason, score_reason,
                                 exec_price_reason)

# directive §5 — the execution-state vocabulary
STATUS_PENDING = "PENDING"
STATUS_SUBMITTED = "SUBMITTED"
STATUS_ACCEPTED = "ACCEPTED"
STATUS_REJECTED = "REJECTED"
STATUS_FAILED = "FAILED"
STATUS_CANCELLED = "CANCELLED"
STATUS_UNKNOWN = "UNKNOWN"


def _finite(value: Any) -> Optional[float]:
    if value is None or isinstance(value, bool):
        return None
    try:
        f = float(value)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def _alert_age_s(game: dict) -> Optional[float]:
    """The age of the alert's current projector observation, in seconds —
    the freshness of the state the alert verdict was computed from."""
    from datetime import datetime as dt
    proj = game.get("projector") or {}
    cap = proj.get("captured_at")
    if not cap:
        return None
    try:
        t = dt.fromisoformat(str(cap).replace("Z", "+00:00"))
    except ValueError:
        return None
    now = dt.now(timezone.utc)
    return max(0.0, (now - t).total_seconds())


def evaluate(game: dict, *, cfg: BettingConfig, store: BettingStore,
             enabled: bool, unit_price: Optional[float],
             stats: dict, claim: bool = True,
             game_enabled: bool = True,
             balance: Optional[float] = None) -> dict:
    """Evaluate ONE game's payload as a potential execution candidate.

    Returns ``{"decision": "EXECUTE"|"NO_BET"|"WOULD_BET", "reason":
    ..., "candidate": {...}|None}``.  In DRY_RUN a passing evaluation is
    reported as ``WOULD_BET`` (§11) with the full would-be stake.
    """
    ik = None
    # ── 1. the kill switch (persisted; OFF unless explicitly enabled) ──
    if not enabled:
        return _no("auto_betting_off", ik)
    if not game_enabled:
        return _no("PER_GAME_AUTO_BET_OFF", ik)
    # ── 2+3. the EXECUTION verdict ────────────────────────────────────
    # The alert's own class bar is 1.04 and STAYS 1.04: it is the signal, the
    # dashboard's on-screen alert, and what the frozen historical analysis
    # replays.  What is TRADED is gated by the relaxed bar served as
    # under_alert_exec_armed — the alert often only clears 1.04 once PokerBet
    # has pulled the total, which is the whole reason to move earlier.
    #
    # An ABSENT verdict falls back to the strict alert, so a payload that does
    # not carry the field can only ever be TIGHTER, never looser.
    ua = game.get("under_alert") or {}
    armed = game.get("under_alert_exec_armed")
    if armed is None:
        armed = ua.get("active") is True
    if armed is not True:
        return _no("alert_not_active", ik)
    if (game.get("under_alert_eligibility") or {}).get("eligible") is not True:
        return _no("alert_not_eligible", ik)
    # ── identity: the alert must carry its checkpoint id ──────────────
    # (armed at the relaxed bar the alert block itself may read inactive, so
    # fall back to the ONE progress checkpoint the alert is defined on)
    _ck = ua.get("checkpoint")
    if _ck is None:
        _ck = int(EXEC_MIN_PROGRESS_PCT)
    alert_id = f"{game.get('game_id')}|{_ck}"
    # ── STALE-LINE RETRIES (operator directive 2026-10-28): a stale captured
    # market may still be bettable against the book's LIVE betslip, and the
    # provider verifies line and price there before it submits.  An attempt
    # therefore carries its own identity so the ledger records each retry
    # separately instead of collapsing them into one duplicate claim.  The
    # poll path never sets this key, so its behaviour is unchanged.
    _attempt = 0
    try:
        _attempt = max(0, int(game.get("under_alert_attempt") or 0))
    except (TypeError, ValueError):
        _attempt = 0
    if _attempt > 0:
        alert_id = f"{alert_id}#r{_attempt}"
    checkpoint = str(_ck)
    game_id = str(game.get("game_id") or "")
    if not game_id or _ck is None:
        return _no("alert_identity_missing", ik)
    ik = f"{game_id}|{checkpoint}|{alert_id}"
    # ── R4: ONE auto-bet per game (operator directive 2026-10-06) ─────
    # A REAL bet already placed for this game is never auto-bet again — the
    # once-per-game rule is per GAME, so a later checkpoint re-firing for the
    # same game must NOT produce a second bet.
    try:
        if store.has_placed_bet(game_id):
            return _no("one_bet_per_game", ik)
    except Exception:
        pass
    # ── 4. game genuinely live (the eligibility reason is the same one
    #       the alert gate used; live games carry reason null) ─────────
    if game.get("live") is not True:
        return _no("game_not_live", ik)
    # ── alert freshness (§6: stale alerts rejected) ───────────────────
    age = _alert_age_s(game)
    if age is None or age > cfg.alert_max_age_s:
        return _no("alert_stale", ik)
    # ── 5. required live market information present ───────────────────
    market = game.get("market") or {}
    line = _finite(market.get("total_line"))
    trig_line = _finite(ua.get("trigger_line"))
    if line is None or line <= 0:
        return _no("market_missing", ik)
    proj = game.get("projector") or {}
    if _finite(proj.get("required_pts_per_min")) is None \
            or _finite(proj.get("progress_pct")) is None:
        return _no("market_missing", ik)
    # ── 5b. the EXECUTION WINDOW, SCORE FLOOR + PRICE FLOOR ──────────
    # placed only in the progress band [75%, 92%] — 75 is the alert's own
    # floor, 92 the top of the last fully-quoted band (the observed
    # unfillable attempts were at 94-96%); only once enough points are on
    # the board (the provider phantoms a fresh game as "4th Quarter, 0-0",
    # which lands exactly on the floor); and only at a price at or above the
    # FLAT TRADE floor (TRADE_MIN_UNDER_PRICE, 1.60), because the operator's
    # criterion is positive EV and a hit rate alone never licenses a trade.
    # All come from the ONE definition in blm_v4.trade_window, shared with the
    # dashboard's BETTABLE badge.  The price leg reads the TRADE floor
    # (trade_price_reason), NOT the per-band break-even min_price_for (1.85),
    # which is retained for the frozen analysis.
    window_reason = execution_window_reason(proj.get("progress_pct"))
    if window_reason is not None:
        return _no(window_reason, ik)
    low_score = score_reason(proj.get("current_total_points"))
    if low_score is not None:
        return _no(low_score, ik)
    below_break_even = exec_price_reason(market.get("under_odds"))
    if below_break_even is not None:
        return _no(below_break_even, ik)
    # ── limits must be CONFIGURED before any stake math (§9): an
    #    unconfigured limit cannot be enforced, so betting is blocked —
    #    exactly what the dashboard's "NOT CONFIGURED — betting blocked"
    #    status line promises.  Set BETTING_MAX_STAKE_PER_BET and
    #    BETTING_MAX_BETS_PER_DAY to arm.
    #
    #    The DAILY EXPOSURE ceiling is OPTIONAL (operator directive
    #    2026-10-08): leaving BETTING_MAX_DAILY_EXPOSURE unset REMOVES it.
    #    The per-bet cap and the daily bet count remain mandatory and are the
    #    binding risk bounds (200 bets x 1000.00 ZAR worst case per day).
    if cfg.max_stake_per_bet is None or cfg.max_bets_per_day is None:
        return _no("limits_not_configured", ik)
    # ── 6. stake amount valid (unit-based staking) ────────────────────
    unit_price = _finite(unit_price)
    if unit_price is None or unit_price <= 0:
        return _no("unit_price_invalid", ik)
    if unit_price < cfg.min_unit_price or unit_price > cfg.max_unit_price:
        return _no("unit_price_out_of_range", ik)
    units = _finite(cfg.stake_units)
    if units is None or units <= 0:
        return _no("stake_units_invalid", ik)
    # ── 6b. LADDER (operator directive 2026-10-30) ────────────────────
    # A win-progression selected from the UI: rung 1 stakes the configured
    # unit, each consecutive win adds a FIXED step (0.8u default), a loss
    # returns to rung 1, and at the chosen depth a win banks the cycle.
    # The rung is DERIVED from settlements (blm_v4.betting.settlement), never
    # stored, so a restart cannot resume on a stale rung.
    #
    # NO FIXED UNIT CEILING (operator ruling 2026-11-26): "1 unit" is the
    # variable amount (unit_price), not a maximum.  Ladder rungs and cohort
    # overlays may both carry more than one unit; the binding bounds are the
    # money limits below — cfg.max_stake_per_bet (R2 000), the daily count,
    # the optional daily exposure and the account balance.
    ladder_depth = 0
    try:
        ladder_depth = _ladder.depth(store.get_config("ladder_wins", "0"))
    except Exception:
        ladder_depth = 0
    if ladder_depth:
        try:
            rung = _settlement.current_rung(store.db_path, ladder_depth,
                                            unit_price=unit_price)
        except Exception:
            rung = 1
        units = _ladder.stake_units(rung, units)
        if units != units or units <= 0:      # NaN / non-positive
            return _no("ladder_stake_invalid", ik)
    # ── 6c. BET CLASS (operator directive 2026-11-26) ─────────────────
    # The bracket multiplies the BASE unit; the class bounds the stake.  A
    # NO_BET verdict is the break-even floor — the cohort does not beat this
    # price, so there is no stake at which the bet is correct.  A ladder rung
    # stays authoritative (a progression already sizes the stake); class
    # staking is flat-only.
    _tc = game.get("trade_class") or {}
    if not _tc:
        # ONE resolver: a payload from the poll worker (or the manual path) gets the
        # same class the lane computed, instead of silently booking 1u
        try:
            from . import classes as _classes
            _cfg = _classes.config_from(lambda k: store.get_config(k, ""))
            _perfs = {}
            for _code in ((game.get("trade_cohort") or {}).get("codes") or ()):
                _p = store.class_perf_latest(_code, _cfg.get("bet_class_basis", "marginal"))
                if not _p or not _p.get("n"):
                    _p = store.class_perf_latest(_code, "archive") or _p
                _perfs[_code] = _p
            _tc = _classes.for_game(game=game, perfs_by_code=_perfs,
                                    price=game.get("market", {}).get("under_odds"),
                                    cfg=_cfg)
        except Exception:
            _tc = {}
    if _tc.get("bet_class") == "NO_BET":
        return _no(_tc.get("refusal") or "class_floor_no_bet", ik)
    _mult = _finite(_tc.get("units"))
    if _tc.get("enabled") and _mult is not None and _mult > 0 and not ladder_depth:
        units = round(units * _mult, 4)
        if units != units or units <= 0:
            return _no("stake_units_invalid", ik)
    stake_amount = round(unit_price * units, 2)
    # ── R5 (operator directive 2026-10-06): if the account BALANCE is below
    #    one unit, stake the WHOLE balance instead of the unit.
    if balance is not None and 0 < balance < stake_amount:
        stake_amount = round(balance, 2)
        # the one-unit floor applied here; a ladder rung must keep its units
        units = round(stake_amount / unit_price, 4)
    if stake_amount <= 0 or not math.isfinite(stake_amount):
        return _no("stake_calculation_failed", ik)
    if cfg.max_stake_per_bet is not None \
            and stake_amount > cfg.max_stake_per_bet:
        return _no("max_stake_exceeded", ik)
    # ── 7+8. daily limits (server-side authority only) ────────────────
    if not stats.get("verifiable"):
        return _no("limits_unverifiable", ik)
    if cfg.max_bets_per_day is not None \
            and stats["bets"] >= cfg.max_bets_per_day:
        return _no("daily_bet_limit_reached", ik)
    if cfg.max_daily_exposure is not None \
            and stats["amount"] + stake_amount > cfg.max_daily_exposure:
        return _no("daily_exposure_reached", ik)
    # ── fingerprint context (RECORDED — never a bet trigger) ──────────
    fp = game.get("under_alert_fingerprint") or {}
    fingerprints_fired = fp.get("fingerprints_fired") or []
    fingerprint_count = fp.get("fingerprint_count")
    # ── canonical Auto-Bet command gate (gap G-07) ────────────────────
    # The ONE shared validator — the rung rule + the three stake modes —
    # that the MANUAL path (blm_v4/betting/api.py) uses too, so the two
    # producers can never diverge.  IMPLEMENTED but deliberately NOT ARMED
    # in production until every Production Wiring Gate passes and the
    # operator authorizes the flip (see blm_v4/betting/command.py).  While
    # disarmed the ladder above stays authoritative and its behaviour is
    # byte-for-byte unchanged.  The autonomous production stake mode is the
    # configured unit size; the live-money authority is cfg.live_money_enabled,
    # enforced again at the execute() boundary.
    if _command.WIRED_INTO_PRODUCTION:
        cmd = _command.validate_for_execution(
            game, source=_command.SOURCE_AUTONOMOUS,
            mode=_stake.PRODUCTION_AUTO_BET, unit_size=unit_price,
            authorized=True, authorized_by="autonomous_worker",
            idempotency_key=f"auto:{ik}")
        if cmd["decision"] != _command.ALLOW:
            return _no(cmd["reason"], ik)
    # ── 10. idempotent claim — AFTER all other gates passed ───────────
    execution_id = "bet-" + hashlib.sha256(ik.encode("utf-8")).hexdigest()[:20]
    rec = {
        "execution_id": execution_id,
        "idempotency_key": ik,
        "game_id": game_id,
        "alert_id": alert_id,
        "checkpoint": checkpoint,
        "market": "TOTAL",
        "selection": "UNDER",
        "triggered_line": trig_line,
        "price": _finite(market.get("under_odds")),
        "unit_price": unit_price,
        "stake_units": units,
        "stake_amount": stake_amount,
        "requested_amount": stake_amount,
        "simulated_amount": stake_amount if cfg.dry_run else None,
        "unit_limit": unit_price,
        "status": STATUS_PENDING,
    }
    if claim:
        claimed, existing = store.claim(rec)
        if not claimed:
            return {"decision": "NO_BET", "reason": "duplicate_execution",
                    "idempotency_key": ik, "existing": existing,
                    "candidate": None}
        # ADOPT THE ROW THE STORE ACTUALLY CLAIMED.  A transiently-BLOCKED
        # claim is re-claimed under its OWN identity (``<key>#rc<N>`` with a
        # fresh execution_id) and that row is what the store returns; keeping
        # the pre-claim id here made every write below land on the original
        # BLOCKED row while the row that carried the attempt sat PENDING
        # forever (observed 2026-11-24: 76 orphaned PENDING rows, and the
        # blocked row's resolved_at kept advancing as if it had been retried).
        if isinstance(existing, dict):
            execution_id = existing.get("execution_id") or execution_id
            ik = existing.get("idempotency_key") or ik
        store.audit(
        "claimed", idempotency_key=ik, execution_id=execution_id,
        reason="all ten conditions satisfied",
        details={
            "why": "production UNDER alert active (under_alert.active)",
            "alert_id": alert_id,
            "checkpoint": checkpoint,
            "fingerprints_present": fingerprints_fired,
            "fingerprint_count": fingerprint_count,
            "stake_calculation": {
                "unit_price": unit_price, "stake_units": units,
                "stake_amount": stake_amount},
            "dry_run": cfg.dry_run,
        })
    return {
        "decision": "WOULD_BET" if cfg.dry_run else "EXECUTE",
        "reason": "all_conditions_satisfied",
        "candidate": {
            "execution_id": execution_id,
            "idempotency_key": ik,
            "game_id": game_id,
            "alert_id": alert_id,
            "checkpoint": checkpoint,
            "market": "TOTAL",
            "selection": "UNDER",
            "triggered_line": trig_line,
            "price": _finite(market.get("under_odds")),
            "unit_price": unit_price,
            "stake_units": units,
            "stake_amount": stake_amount,
            "fingerprints_present": fingerprints_fired,
            "fingerprint_count": fingerprint_count,
        },
    }


def _accepted_price(result: dict) -> Optional[float]:
    """The odds the platform ACTUALLY took, in order of authority.

    ``odds_accepted`` is what the slip echoed back after an "accept odds
    changes" resubmit — the number the bet is settled on, so it wins.  When
    there is no echo, ``observed_odds`` (what the slip showed at read time) is
    the honest fallback.  The REQUESTED price is never used here: persisting it
    is how a ledger drifts away from the account it claims to describe.
    """
    for row in reversed(list(result.get("odds_accepted") or [])):
        cand = row.get("accepted") if isinstance(row, dict) else None
        if not isinstance(cand, (int, float)):
            continue
        if float(cand) > 1.0:
            return float(cand)
    observed = result.get("observed_odds")
    if not isinstance(observed, (int, float)):
        return None
    return float(observed) if float(observed) > 1.0 else None


def execute(candidate: dict, *, cfg: BettingConfig, store: BettingStore,
            provider, authorization: Optional[str] = None) -> dict:
    """Submit one claimed candidate to the provider and record the HONEST
    outcome.  In DRY_RUN the DryRunProvider answers ACCEPTED with a
    dry-run reference; no network call, no credentials (§11).

    ``authorization`` is the ONE-SHOT manual token that the manual endpoint has
    already bound, validated and CONSUMED against this exact wager.  With the
    global AUTO-BET switch OFF it lets that single wager reach the provider,
    which is the whole point of REAL_MONEY_TEST mode: one manual bet without
    re-arming the autonomous engine.  Every autonomous caller passes nothing,
    so the kill switch still blocks them exactly as before — the token can only
    ever authorise the ONE wager it was consumed for, never a path or a retry.
    """
    execution_id = candidate["execution_id"]
    ik = candidate["idempotency_key"]
    # The kill switch is re-read at the submission boundary; a worker's
    # earlier polling check cannot authorize a later provider call.
    if not store.is_enabled() and not authorization:
        store.update_status(execution_id, "BLOCKED",
                            error_code="GLOBAL_KILL_SWITCH",
                            error_message="global betting kill switch is OFF",
                            rejection_reason="GLOBAL_KILL_SWITCH")
        return {"status": "BLOCKED", "error_code": "GLOBAL_KILL_SWITCH"}
    if not cfg.dry_run and cfg.live_money_enabled is False:
        # unreachable by construction (live_money_enabled == not dry_run)
        # — kept as a belt-and-braces stop before any real submission
        store.update_status(execution_id, STATUS_CANCELLED,
                            error_code="DRY_RUN_REQUIRED")
        return {"status": STATUS_CANCELLED}
    # ── ACCOUNT IDENTITY GUARD (directive GATE 8, 2026-09-28) ────────
    # account mismatch → NO BET, verified at the submission boundary —
    # the last point before any provider interaction.  Fail-closed: an
    # identity-requiring provider that cannot prove BOTH sides of the
    # identity comparison is blocked, never assumed to match.  Providers
    # without account identity (DryRunProvider) are exempt by design —
    # there is no real submission to mis-bind.
    mismatch = verify_account(provider)
    # A fail-closed guard that refuses silently is indistinguishable from a
    # switch nobody turned on (2026-11-25: 53 refusals, nine hours, no bet, no
    # log line).  Watch the guard so an unprovable account is LOUD and audited
    # once per episode — the refusal itself is unchanged.
    if identity_watch.observe(
            required=bool(getattr(provider, "requires_account_identity",
                                  False)),
            reason=mismatch):
        store.audit("identity_stall", idempotency_key=ik,
                    execution_id=execution_id,
                    reason=(mismatch or "")[:300],
                    details={"guard": "account_identity",
                             "result": "BLOCKED",
                             "kind": identity_watch.snapshot()["state"],
                             "note": "autobet is armed but cannot prove the "
                                     "signed-in account; every candidate "
                                     "is refused until the read recovers"})
    if mismatch:
        store.update_status(execution_id, "BLOCKED",
                            error_code="ACCOUNT_MISMATCH",
                            error_message=mismatch[:300],
                            rejection_reason="ACCOUNT_MISMATCH")
        store.audit("result", idempotency_key=ik,
                    execution_id=execution_id,
                    reason=mismatch[:300],
                    details={"result": "BLOCKED",
                             "guard": "account_identity"})
        return {"status": "BLOCKED", "error_code": "ACCOUNT_MISMATCH"}
    store.update_status(execution_id, "SUBMITTING")
    # ── GATE RE-VALIDATION AT THE SUBMISSION BOUNDARY (2026-10-29) ────
    # The gate is evaluated once, at CLAIM time.  Measured on prod: claim
    # 22:52:14.548, submit 22:53:25.428 — 71 seconds in which the game moved
    # from a passing state (75.0%, pace 1.116, shortfall -0.15) to one the
    # cohort would have refused (77.5%, shortfall -0.38), and still got filled.
    # Same reason the kill switch is re-read here: an earlier check cannot
    # authorise a later provider call.  Fails CLOSED on an unprovable state.
    _refusal = _reval.revalidate(candidate) if _reval.enabled() else None
    if _refusal is not None:
        _code, _why = _refusal
        store.update_status(execution_id, STATUS_FAILED,
                            error_code=_code, error_message=_why[:300],
                            rejection_reason=_code)
        store.audit("result", idempotency_key=ik, execution_id=execution_id,
                    reason=_why[:300],
                    details={"result": "FAILED", "guard": "revalidation",
                             "error_code": _code})
        return {"status": STATUS_FAILED, "error_code": _code}
    try:
        result = provider.submit(
            execution_id=execution_id, game_id=candidate["game_id"],
            alert_id=candidate["alert_id"],
            selection=candidate["selection"], price=candidate["price"],
            stake_amount=candidate["stake_amount"],
            market=candidate.get("market", "TOTAL"),
            line=candidate.get("triggered_line", candidate.get("price")))
    except ProviderUnavailable as e:
        store.update_status(execution_id, STATUS_FAILED,
                            error_code="PROVIDER_UNAVAILABLE",
                            error_message=str(e)[:300])
        store.audit("result", idempotency_key=ik,
                    execution_id=execution_id,
                    reason=str(e)[:300], details={"result": "FAILED"})
        return {"status": STATUS_FAILED,
                "error_code": "PROVIDER_UNAVAILABLE"}
    except ProviderAmbiguous as e:
        store.update_status(execution_id, STATUS_UNKNOWN,
                            error_code="PROVIDER_AMBIGUOUS",
                            error_message=str(e)[:300])
        store.audit("result", idempotency_key=ik,
                    execution_id=execution_id,
                    reason=str(e)[:300], details={"result": "UNKNOWN"})
        return {"status": STATUS_UNKNOWN,
                "error_code": "PROVIDER_AMBIGUOUS"}
    except Exception as e:  # after submission boundary, outcome is ambiguous
        store.update_status(execution_id, STATUS_UNKNOWN,
                            error_code="EXECUTION_EXCEPTION",
                            error_message=str(e)[:300])
        store.audit("result", idempotency_key=ik,
                    execution_id=execution_id,
                    reason=f"exception: {str(e)[:200]}",
                    details={"result": "UNKNOWN"})
        return {"status": STATUS_UNKNOWN, "error_code": "EXECUTION_EXCEPTION"}

    status = result.get("status")
    if status not in (STATUS_SUBMITTED, STATUS_ACCEPTED, STATUS_REJECTED,
                      STATUS_FAILED, STATUS_UNKNOWN):
        store.update_status(execution_id, STATUS_UNKNOWN,
                            error_code="PROVIDER_RESPONSE_INVALID",
                            error_message=f"unmapped status {status!r}")
        return {"status": STATUS_UNKNOWN,
                "error_code": "PROVIDER_RESPONSE_INVALID"}
    # ── the price the bet was ACTUALLY taken at (2026-11-02) ──────────
    # The claim wrote the REQUESTED price.  If the platform re-priced on the
    # "accept odds changes" path, an ACCEPTED row that keeps the requested
    # price mis-states every P&L number derived from it.  The provider echoes
    # what the slip took (``odds_accepted``) or, failing that, what the slip
    # showed (``observed_odds``); persist that and record the drift.
    accepted_price = (_accepted_price(result)
                      if status == STATUS_ACCEPTED else None)
    requested_price = candidate.get("price")
    drift = None
    if accepted_price is not None and requested_price is not None:
        try:
            drift = round(float(accepted_price) - float(requested_price), 4)
        except (TypeError, ValueError):
            drift = None
    store.update_status(execution_id, status,
                        provider_ref=result.get("provider_ref"),
                        error_code=result.get("error_code"),
                        error_message=result.get("error_message"),
                        accepted_amount=result.get("accepted_amount"),
                        price=accepted_price,
                        simulated_amount=(candidate.get("stake_amount")
                                          if cfg.dry_run and status == STATUS_ACCEPTED
                                          else None),
                        execution_state=("WOULD_BET" if cfg.dry_run
                                         and status == STATUS_ACCEPTED else status),
                        rejection_reason=(result.get("error_message")
                                          if status in (STATUS_REJECTED, STATUS_FAILED)
                                          else None))
    store.audit("result", idempotency_key=ik, execution_id=execution_id,
                reason=result.get("error_message") or status,
                details={"result": status,
                         "provider": getattr(provider, "name", "?"),
                         "provider_ref": result.get("provider_ref"),
                         "price_requested": requested_price,
                         "price_accepted": accepted_price,
                         "price_drift": drift})
    return {"status": status, "provider_ref": result.get("provider_ref"),
            "price": accepted_price}


def _no(reason: str, ik: Optional[str]) -> dict:
    return {"decision": "NO_BET", "reason": reason, "candidate": None}
