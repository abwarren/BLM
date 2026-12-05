"""The betting API — status + settings, all server-authoritative.

Credentials NEVER appear here: the status payload reports boolean
presence only.  The frontend cannot raise limits, cannot touch the
dry-run mode, and cannot enable auto betting beyond what the server's
own configuration permits — the switch the frontend flips is the
persisted kill switch, and the DRY_RUN authority sits above it.
"""
from __future__ import annotations

import math
import hashlib
import os
import sqlite3
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, HTTPException

from blm_v4.betting.config import BettingConfig, credentials_present
from blm_v4.betting import ladder as _ladder
from blm_v4.betting.executor import evaluate, execute
from blm_v4.betting.fixture_context import (CONTEXT_FIELDS, bet_line_context,
                                            fixture_context, recorded_finals,
                                            source_urls)
from blm_v4.betting.provider import (
    browser_submit_authorized,
    provider_from_config,
)
from blm_v4.betting.store import BettingStore
from blm_v4.betting import command as _command
from blm_v4.betting import market_heat
from blm_v4.betting import identity_watch
from blm_v4.betting import cohort_select as _cohort
from blm_v4.betting import z_cohort as _z_cohort
from blm_v4.betting.cohort_units import _sel_config_for
from blm_v4.betting import stake as _stake

router = APIRouter(prefix="/api/v4/betting", tags=["blm-v4-betting"])

_store: Optional[BettingStore] = None
_cfg: Optional[BettingConfig] = None
_live_payload_fn = None
_balance_fn = None


def configure_betting(store: BettingStore, cfg: BettingConfig,
                      live_payload_fn=None, balance_fn=None) -> None:
    """Wire the process-wide store/config (called from server.py).

    ``balance_fn`` is the FAST LANE's own provider read: the provider is
    thread-affine (Playwright), so the API must never build a second one.  A
    missing callable simply reports ``provider_balance: None``.
    """
    global _store, _cfg, _live_payload_fn, _balance_fn
    _store = store
    _cfg = cfg
    # the market-heat OPERATOR SWITCH lives in betting_config and outranks the
    # deployment env; read it once here so enabled() stays I/O-free per pass.
    try:
        market_heat.load_persisted_override(cfg.db_path)
    except Exception:            # a broken store must not stop the API wiring
        pass
    try:
        _cohort.load_persisted_override(cfg.db_path)
    except Exception:            # default mode on a broken store
        pass
    if live_payload_fn is not None:
        _live_payload_fn = live_payload_fn
    if balance_fn is not None:
        _balance_fn = balance_fn


def _require() -> tuple[BettingStore, BettingConfig]:
    if _store is None or _cfg is None:
        raise HTTPException(status_code=503,
                            detail="betting layer not configured")
    return _store, _cfg


def _ladder_live_state(store, cfg) -> dict:
    """Rung + the stake the NEXT bet will carry.  Never breaks the status call.

    ``ladder_pending`` = a placed bet is still awaiting its result, so — operator
    directive 2026-11-19 — the next stake is rung 1 and the increase is deferred
    until that result lands.  Bets whose final can NEVER prove a result (an
    INVALID verdict, or a final stamped before the bet itself) are counted
    separately: they reset the rung at their point in history but must not make
    the flag read pending for ever.
    """
    off = {"ladder_rung": 0, "ladder_next_units": None,
           "ladder_next_stake": None, "ladder_pending": False,
           "ladder_pending_bets": 0, "ladder_pending_oldest_at_utc": None,
           "ladder_unprovable_bets": 0}
    try:
        d = _ladder.depth(store.get_config("ladder_wins", "0"))
        if d == 0:
            return off
        from blm_v4.betting import settlement as _settlement
        unit_price = store.get_unit_price() or 0.0
        rung = _settlement.current_rung(store.db_path, d, unit_price=unit_price)
        units = _ladder.stake_units(rung, cfg.stake_units)
        unconfirmed = _settlement.pending_bets(store.db_path, unit_price=unit_price)
        in_flight = [p for p in unconfirmed if p["reason"] == "no_result_row"]
        return {"ladder_rung": rung, "ladder_next_units": units,
                "ladder_next_stake": round(units * unit_price, 2),
                "ladder_pending": bool(in_flight),
                "ladder_pending_bets": len(in_flight),
                "ladder_pending_oldest_at_utc":
                    in_flight[0]["submitted_at_utc"] if in_flight else None,
                "ladder_unprovable_bets": len(unconfirmed) - len(in_flight)}
    except Exception:
        return off


@router.get("/status")
def betting_status() -> dict:
    """AUTO BETTING switch state, dry-run mode, today's stats and recent
    executions.  Fail-closed: any store error reads as OFF/empty."""
    store, cfg = _require()
    enabled = store.is_enabled()
    unit_price = store.get_unit_price()
    stats = store.today_stats()
    limit = cfg.max_daily_exposure
    remaining = None
    if stats["verifiable"] and limit is not None:
        remaining = max(0.0, round(limit - stats["amount"], 2))

    # Recent executions + the canonical fixture URL for each GameId, so the
    # panel can link the id to the fixture the board recorded (never a URL
    # inferred from the id).
    recent = [_public_execution(r) for r in store.recent(25)]
    _attach_source_urls(recent, cfg)

    # In DRY_RUN the stake totals are SIMULATED EXPOSURE — no real money
    # has moved.  The mandate (§8) requires the two to never be mixed.
    # ``amount_real`` is always R0.00 in DRY_RUN; ``amount_simulated``
    # carries the would-be total so the limits engine still operates
    # correctly.  The frontend renders the appropriate label based on
    # ``dry_run``.
    amount_raw = (round(stats["amount"], 2)
                  if stats["amount"] is not None else None)
    today_block = {
        "bets": stats["bets"],
        "units": (round(stats["bets"] * cfg.stake_units, 2)
                  if stats["bets"] is not None else None),
        # amount: the value that matters for limit enforcement (simulated
        # in DRY_RUN, real in LIVE) — the limits engine uses this.
        "amount": amount_raw,
        # explicit split so the frontend can label correctly (§8)
        "amount_real": 0.0 if cfg.dry_run else amount_raw,
        "amount_simulated": amount_raw if cfg.dry_run else 0.0,
        "is_simulated": cfg.dry_run,
        "remaining_exposure": remaining,
    }
    return {
        "enabled": enabled,
        "dry_run": cfg.dry_run,
        "live_money_enabled": cfg.live_money_enabled,
        # the SECOND server-side interlock — read LIVE (call time) so the UI
        # shows the real authority, never a cosmetic toggle
        "browser_submit_authorized": browser_submit_authorized(),
        "mode": "DRY_RUN" if cfg.dry_run else "LIVE",
        "unit_price": unit_price,
        "stake_units": cfg.stake_units,
        # ladder depth 0 = off; 3-7 = bank after that many consecutive wins
        "ladder_wins": _ladder.depth(store.get_config("ladder_wins", "0")),
        "ladder_step": _ladder.step_units(),
        "ladder_factor": _ladder.factor(),
        **_ladder_live_state(store, cfg),
        # The per-bet money cap expressed in units at the CURRENT unit price
        # (operator ruling 2026-11-26: "1 unit" is the variable amount, not a
        # ceiling; cfg.max_stake_per_bet — R2 000 — is the binding bound).
        "max_stake_units": (round(cfg.max_stake_per_bet / unit_price, 4)
                            if (cfg.max_stake_per_bet and unit_price) else None),
        "max_stake_per_bet": cfg.max_stake_per_bet,
        "max_bets_per_day": cfg.max_bets_per_day,
        "max_daily_exposure": limit,
        "game_controls": store.game_controls(),
        # the SIGNED-IN account balance as the lane last read it.  None means
        # UNREADABLE — never a guessed or cached number (R5 depends on it).
        "provider_balance": _balance_now(),
        "today": today_block,
        "credentials": credentials_present(),   # booleans ONLY
        "recent": recent,
        # The MARKET-HEAT operator switch + the live verdict behind it — the
        # SAME module the arming lane calls (120 s cache, fail-open).  A status
        # read must never fail on it.
        "market_heat_enabled": market_heat.enabled(),
        "market_heat": _market_heat_payload(),
        # Cohort selector: the PERSISTED mode and z-layer arming state the
        # three buttons render.  Never guess a value from the UI.
        "cohort_mode": _cohort.get(),
        "z_cohort_enabled": _z_cohort.enabled(),
        "z_cohort_floor": _z_cohort.z_floor(),
        "cohort_layers": _cohort_status(_require()[0]),
        # Identity-guard health.  A non-zero count means the browser went blind
        # inside a bet window and the claim was refused — an operational fault
        # the dashboard must surface, never a number to hide in the ledger.
        "identity_blocks_today": store.account_mismatch_today(),
        # Live identity-guard health: whether the browser can PROVE the signed-in
        # account right now, how many refusals in a row, and since when.  A
        # stalled read refuses every candidate while the lane still looks armed,
        # so the dashboard must be able to say so out loud.
        "identity_health": identity_watch.snapshot(),
        # Checkpoints killed by a FAILED claim that policy does not allow to be
        # retried.  Non-zero while the lane is armed means it is finding
        # candidates it can never execute (2026-11-26: 118 of 123 passes).
        "burned_checkpoints_today": store.burned_checkpoints_today(),
    }


def _cohort_status(store) -> list[dict]:
    """Persisted ON/OFF + unit size for each overlay layer.  Never raises."""
    out = []
    for layer in _cohort.LAYERS:
        cfg = _cohort.layer_config(layer)
        try:
            e = store.get_config(_cohort.layer_enabled_key(layer), None)
            u = store.get_config(_cohort.layer_units_key(layer), None)
            if e is not None:
                cfg["enabled"] = str(e).strip().lower() in ("1", "true", "yes", "on")
            if u is not None:
                parsed = float(u)
                if parsed > 0:
                    cfg["units"] = parsed
        except Exception:
            pass
        out.append(cfg)
    return out


def _market_heat_payload() -> dict:
    """The guardrail verdict for the dashboard button.  Never raises."""
    try:
        return market_heat.state()
    except Exception:
        return {"enabled": market_heat.enabled(), "tripped": None,
                "error": "unavailable"}


def _public_execution(r: dict) -> dict:
    """The frontend-safe view of one execution record (§7).  No internal
    error detail beyond the short provider message; no credentials ever
    existed on the record."""
    status = r.get("status")
    return {
        "execution_id": r.get("execution_id"),
        "game_id": r.get("game_id"),
        "alert_id": r.get("alert_id"),
        "checkpoint": r.get("checkpoint"),
        "market": r.get("market"),
        "line": r.get("triggered_line"),
        "selection": r.get("selection"),
        "price": r.get("price"),
        "unit_price": r.get("unit_price"),
        "stake_units": r.get("stake_units"),
        "stake_amount": r.get("stake_amount"),
        "requested_amount": r.get("requested_amount"),
        "accepted_amount": r.get("accepted_amount"),
        "simulated_amount": r.get("simulated_amount"),
        "unit_limit": r.get("unit_limit"),
        "rejection_reason": r.get("rejection_reason"),
        "status": r.get("status"),
        "execution_state": (r.get("execution_state") or status),
        "provider_ref": r.get("provider_ref"),
        "error_code": r.get("error_code"),
        "error_message": r.get("error_message"),
        "requested_at_utc": r.get("requested_at_utc"),
        "submitted_at_utc": r.get("submitted_at_utc"),
        "resolved_at_utc": r.get("resolved_at_utc"),
        "elapsed_ms": r.get("elapsed_ms"),
        "day_utc": r.get("day_utc"),
    }


def _current_games() -> list[dict]:
    if _live_payload_fn is None:
        raise HTTPException(status_code=503,
                            detail="live game authority is unavailable")
    try:
        result = _live_payload_fn() or []
        return result.get("games", []) if isinstance(result, dict) else result
    except Exception:
        raise HTTPException(status_code=503,
                            detail="live game authority is unavailable")


@router.get("/game/{game_id}/state")
def game_betting_state(game_id: str) -> dict:
    """Server-authoritative game eligibility and latest ledger state."""
    store, cfg = _require()
    game = next((g for g in _current_games()
                 if str(g.get("game_id")) == str(game_id)), None)
    if game is None:
        raise HTTPException(status_code=404, detail="canonical game not found")
    enabled = store.is_enabled()
    check = evaluate(game, cfg=cfg, store=store, enabled=enabled,
                     unit_price=store.get_unit_price(),
                     stats=store.today_stats(), claim=False,
                     game_enabled=store.is_game_enabled(game_id))
    latest = store.latest_for_game(game_id)
    reason = check.get("reason")
    if reason == "auto_betting_off":
        reason = "GLOBAL_KILL_SWITCH"
    eligible = check["decision"] != "NO_BET"
    return {
        "game_id": game_id,
        "auto_bet_enabled": enabled,
        "game_auto_bet_enabled": store.is_game_enabled(game_id),
        "eligible": eligible,
        "blocked_reason": None if eligible else reason,
        "decision": check["decision"],
        "state": (latest or {}).get("execution_state") or
                 (latest or {}).get("status") or
                 ("ARMED" if enabled and eligible else "BLOCKED" if not eligible else "IDLE"),
        "latest_execution": _public_execution(latest) if latest else None,
        "reconciliation_state": ((latest or {}).get("status")
                                 if latest and latest.get("status") in
                                 ("UNKNOWN", "RECONCILING", "EXPIRED")
                                 else "NOT_REQUIRED"),
    }


@router.post("/game/{game_id}/auto-bet")
def set_game_auto_bet(game_id: str, payload: dict) -> dict:
    """Set a per-game preference; global kill switch remains authoritative."""
    store, _cfg = _require()
    if not isinstance(payload, dict) or type(payload.get("enabled")) is not bool:
        raise HTTPException(status_code=400, detail="enabled must be boolean")
    if not any(str(g.get("game_id")) == str(game_id)
               for g in _current_games()):
        raise HTTPException(status_code=404, detail="canonical game not found")
    store.set_game_enabled(game_id, payload["enabled"])
    return {"game_id": game_id,
            "game_auto_bet_enabled": store.is_game_enabled(game_id),
            "global_auto_bet_enabled": store.is_enabled()}


def _attach_source_urls(rows: list[dict], cfg: BettingConfig) -> None:
    """Attach the canonical PokerBet event URL to ledger rows.

    The dashboard only links a GameId to its fixture when the server supplies
    the URL the board published for that game: the competition path is part
    of the URL, so a link built from the numeric id alone can open a
    DIFFERENT fixture.  A game with no recorded URL gets ``None`` and the
    panel renders a plain id — never a guessed link.
    """
    if not rows or not cfg.db_path:
        return
    try:
        urls = source_urls(Path(cfg.db_path).parent,
                           [r.get("game_id") for r in rows])
    except Exception:      # a link is presentation: never fail the ledger
        urls = {}
    for row in rows:
        row["source_url"] = urls.get(str(row.get("game_id")))


def _attach_fixture_context(rows: list[dict], cfg: BettingConfig) -> None:
    """Join teams / tip-off / recorded final / line-at-bet onto ledger rows.

    THE LINE THE MARGIN USES IS THE MARKET LINE AT SUBMISSION, not the
    ledger's ``triggered_line``: that one is the FROZEN alert line and can
    sit unchanged for tens of minutes while the board moves.  When no
    observation within ``MARKET_LINE_LIVE_S`` exists the frozen trigger line
    is used and labelled ``TRIGGER`` — never silently substituted.

    ``line_minus_final`` is that chosen line − final: positive = the total
    finished UNDER the line (an UNDER won), negative = over.  It is None
    when either side is unknown, and also when the stored final was
    recorded BEFORE the bet (a different replay instance of the same game
    id) — that margin would be meaningless.
    """
    if not rows or not cfg.db_path:
        return
    root = Path(cfg.db_path).parent
    ctx = fixture_context(root, [r.get("game_id") for r in rows])
    lines = bet_line_context(root, [(r.get("game_id"), r.get("requested_at_utc"))
                                    for r in rows])
    for row in rows:
        context = ctx.get(str(row.get("game_id"))) or {}
        for key in CONTEXT_FIELDS:
            row[key] = context.get(key)
        at_bet = lines.get((str(row.get("game_id")), str(row.get("requested_at_utc"))))
        at_bet = at_bet or {"line_at_bet": None, "line_age_s": None,
                            "line_status": "MISSING"}
        row["line_at_bet"] = at_bet["line_at_bet"]
        row["line_age_s"] = at_bet["line_age_s"]
        row["line_status"] = at_bet["line_status"]
        row["trigger_line"] = row.get("line")

        if at_bet["line_status"] == "LIVE" and at_bet["line_at_bet"] is not None:
            row["line"] = at_bet["line_at_bet"]
            row["line_source"] = "MARKET@BET"
        else:
            row["line_source"] = "TRIGGER"

        final = context.get("final_total")
        result_at = context.get("final_result_at")
        settled_before_bet = bool(
            result_at and row.get("requested_at_utc")
            and str(result_at) < str(row.get("requested_at_utc")))
        row["final_before_bet"] = settled_before_bet
        row["line_minus_final"] = (
            round(float(row["line"]) - float(final), 1)
            if row.get("line") is not None and final is not None
            and not settled_before_bet else None)


_BALANCE_CACHE = {"value": None, "at_utc": None}


def set_balance(value) -> None:
    """The FAST LANE's last provider read (called from ITS thread).

    Playwright is thread-affine, so the API never reads the balance itself:
    the lane publishes what it read and the status surface serves that.  A
    non-finite / unparsable value publishes None — UNKNOWN, never a guess.
    """
    import datetime as _dt
    try:
        value = float(value)
    except (TypeError, ValueError):
        value = None
    if value is not None and not (value == value and abs(value) != float("inf")):
        value = None
    _BALANCE_CACHE["value"] = round(value, 2) if value is not None else None
    _BALANCE_CACHE["at_utc"] = _dt.datetime.now(_dt.timezone.utc).strftime(
        "%Y-%m-%dT%H:%M:%SZ")


def _balance_now():
    """The lane's last balance read, or None.  Never raises into the status."""
    if _BALANCE_CACHE["value"] is not None:
        return _BALANCE_CACHE["value"]
    fn = _balance_fn
    if not callable(fn):
        return None
    try:
        value = fn()
    except Exception:
        return None
    try:
        value = float(value)
    except (TypeError, ValueError):
        return None
    return round(value, 2) if value == value else None


@router.get("/candidates")
def betting_candidates(limit: int = 50) -> dict:
    """Every QUALIFYING bet, placed or not (operator directive 2026-11-02).

    This is the decision ledger the fast lane writes: a game that cleared
    every trade leg appears here even when the slip was refused, the limit
    blocked it, or the game had already been bet.  Execution rows stay in
    ``/history``; this endpoint never mixes the two.

    ADDITIVE (integrity fix 2026-11-19): ``placed`` carries, per game id, the
    newest PLACED execution from ``bet_executions``.  Placement is an
    execution fact — some executors (poll worker, manual path) never write a
    ``bet_candidates`` row, so the panel must not infer "no bet" from the
    absence of a PLACED decision row.  The map is read-only and empty when
    nothing was placed.
    """
    store, _cfg = _require()
    recent = store.candidates_recent(limit=max(1, min(int(limit), 500)))
    today = store.candidates_recent(limit=500, day=_utc_day())
    # EVERY game that ever cleared the gate, not just the newest page of
    # decision rows (operator directive 2026-11-02).  The window above is
    # merged in afterwards so recent fixtures keep their per-attempt rows
    # for the panel's dropdown, while older games never fall off.
    merged = {str(r.get("id")): r
              for r in store.candidates_latest_per_game(limit=5000)}
    for r in recent:
        merged.setdefault(str(r.get("id")), r)
    rows = sorted(merged.values(), key=lambda r: r.get("id") or 0,
                  reverse=True)
    # one canonical PokerBet URL per qualifying game, so the panel's GameId
    # opens THAT fixture (both lists: the head row may come from either)
    _attach_source_urls(rows, _cfg)
    _attach_source_urls(today, _cfg)
    gids = sorted({str(r["game_id"]) for r in rows}
                  | {str(r["game_id"]) for r in today})
    placed = store.placed_executions_for(gids)
    # the panel's head row can BE the placed execution, so that map carries
    # the same canonical URL as the decision rows
    _attach_source_urls(list(placed.values()), _cfg)
    return {
        "candidates": rows,
        "limit": max(1, min(int(limit), 500)),
        "today": today,
        "placed": placed,
        # distinct fixtures across the FULL ledger, so the panel can show
        # that the list is complete rather than windowed
        "total_games": len({str(r.get("game_id")) for r in rows}),
    }


def _utc_day() -> str:
    import datetime as _dt
    return _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%d")


@router.get("/candidate-finals")
def betting_candidate_finals() -> dict:
    """Proven final total for EVERY qualifying game, in one read.

    The qualifying-bets panel grades each fixture against its settled total.
    Per-game outcome lookups are ~0.85 s each on prod, so the panel can only
    afford a small window and older rows rendered "—" (operator report
    2026-12-05).  This returns the whole set from ``game_results``, falling
    back to the results-feed sidecar for the torn-tail window where the settle
    workers could not write.  Games with no PROVEN final stay absent; the
    panel keeps rendering "—" rather than implying a result.
    """
    store, cfg = _require()
    gids = store.candidate_game_ids()
    finals = recorded_finals(Path(cfg.db_path).parent, gids)
    return {
        "finals": finals,
        "total_games": len(gids),
        "settled": len(finals),
    }


@router.get("/history")
def betting_history(q: str = "", status: str = "", game_id: str = "",
                   limit: int = 100) -> dict:
    """Searchable execution ledger and audit trail; credential-free only.

    Rows carry read-only fixture context (teams, tip-off, recorded final
    and the line-vs-final difference) so the explorer needs no second
    lookup per row.
    """
    store, cfg = _require()
    executions = store.history(query=q, status=status, game_id=game_id,
                               limit=limit)
    rows = [_public_execution(r) for r in executions]
    _attach_fixture_context(rows, cfg)
    execution_ids = [r["execution_id"] for r in executions]
    audit = []
    for execution_id in execution_ids:
        audit.extend(store.audit_recent(execution_id=execution_id, limit=20))
    audit.sort(key=lambda r: (r.get("at_utc") or "", r.get("id", 0)),
               reverse=True)
    return {
        "executions": rows,
        "audit": audit[:max(1, min(int(limit), 500))],
        "limit": max(1, min(int(limit), 500)),
    }


@router.get("/explorer")
def betting_explorer(from_day: str = "", to_day: str = "", league: str = "",
                     execution: str = "", settlement: str = "",
                     eligibility: str = "", qualification: str = "",
                     cohort: str = "", strategy: str = "",
                     page: int = 1, page_size: int = 100) -> dict:
    """Read-only paged execution analytics for the DB Explorer.

    The response is intentionally bounded to persisted execution evidence.
    It does not synthesize absent signal, eligibility, cohort, or historical
    configuration records.
    """
    _, cfg = _require()
    now = datetime.now(timezone.utc).date()
    if not to_day:
        to_day = now.isoformat()
    if not from_day:
        from_day = (now - timedelta(days=6)).isoformat()
    pipeline_db = Path(os.environ.get("BLM_POKERBET_DB") or
                       (Path(cfg.db_path).parent / "blm_pokerbet.db"))
    from blm_v4.db_explorer_analytics import load_execution_page
    try:
        payload = load_execution_page(
            Path(cfg.db_path), pipeline_db, from_day=from_day, to_day=to_day,
            league=league, execution=execution, settlement_filter=settlement,
            eligibility=eligibility, qualification=qualification,
            cohort=cohort, strategy=strategy,
            page=page, page_size=page_size)
    except (ValueError, OSError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    from blm_v4.live_analytics import under_alert
    from blm_v4.betting.provider import browser_submit_authorized
    from blm_v4.trade_window import TRADE_EXEC_MIN_PRICE
    profile = (under_alert.active_profile()
               if hasattr(under_alert, "active_profile") else None)
    signal_profile = {
        "name": profile.name if profile else "production-default",
        "required_margin": (profile.required_margin if profile
                            else under_alert.REQUIRED_MARGIN),
        "progress_min": (profile.progress_min if profile
                         else under_alert.ALERT_PROGRESS_PCT),
        "progress_max": profile.progress_max if profile else 100.0,
        "min_under_price": profile.min_under_price if profile else None,
        "max_market_age_s": profile.max_market_age_s if profile else None,
    }
    persisted = {}
    try:
        from blm_v4.db_explorer_analytics import _connect_ro
        conn = _connect_ro(Path(cfg.db_path))
        try:
            persisted = {r["key"]: r["value"] for r in conn.execute(
                "SELECT key,value FROM betting_config "
                "WHERE key IN ('auto_betting_enabled','unit_price')")}
        finally:
            conn.close()
    except (OSError, sqlite3.Error):
        persisted = {}
    enabled_value = persisted.get("auto_betting_enabled")
    enabled_text = str(enabled_value).strip().lower() if enabled_value is not None else ""
    unit_value = persisted.get("unit_price")
    try:
        unit_value = float(unit_value) if unit_value is not None else None
    except (TypeError, ValueError):
        unit_value = None
    payload["current_configuration"] = {
        "source": "live BettingConfig, betting_config store, and active alert profile",
        "auto_betting_enabled": (enabled_text in {"true", "1", "yes", "on"}
                                  if enabled_value is not None else None),
        "dry_run": cfg.dry_run,
        "browser_submit": cfg.browser_submit,
        "submission_authorized": browser_submit_authorized(),
        "account_identity_configured": None,
        "kill_switch_enabled": (enabled_text in {"true", "1", "yes", "on"}
                                if enabled_value is not None else None),
        "unit_price": unit_value,
        "stake_units": cfg.stake_units,
        "max_stake_per_bet": cfg.max_stake_per_bet,
        "max_bets_per_day": cfg.max_bets_per_day,
        "max_daily_exposure": cfg.max_daily_exposure,
        "odds_min": TRADE_EXEC_MIN_PRICE,
        "odds_max": None,
        "alert_max_age_s": cfg.alert_max_age_s,
        "market_requirement": "Current market must be LIVE or OPEN.",
        "price_requirement": "Current UNDER odds must be recorded and within the Auto-Bet odds range.",
        "signal_profile": signal_profile,
        "permitted_cohorts": "No cohort allowlist is configured in the Auto-Bet executor.",
        "fingerprint_requirements": "Fingerprints are recorded context, not an Auto-Bet gate.",
        "confidence_threshold": "No confidence threshold is configured in this Auto-Bet path.",
        "ladder_staking": "No ladder progression is applied to Auto-Bet stake sizing; stake_units is flat.",
        "historical_snapshots_available": False,
    }
    return payload




@router.post("/manual")
def manual_bet(payload: dict) -> dict:
    """Place one validated manual Total bet through the same ledger/provider.

    The caller supplies a canonical event ID and idempotency key. Stake is
    a currency amount and is capped at the server-configured unit price.
    """
    store, cfg = _require()
    if not isinstance(payload, dict):
        raise HTTPException(status_code=400, detail="invalid request")
    game_id = payload.get("game_id")
    market = payload.get("market")
    direction = payload.get("direction")
    key = payload.get("idempotency_key")
    if not isinstance(game_id, str) or not game_id.strip():
        raise HTTPException(status_code=400, detail="canonical game_id required")
    if market != "TOTAL":
        raise HTTPException(status_code=400, detail="market must be TOTAL")
    if direction not in ("OVER", "UNDER"):
        raise HTTPException(status_code=400, detail="direction must be OVER or UNDER")
    if not isinstance(key, str) or not 8 <= len(key) <= 128:
        raise HTTPException(status_code=400, detail="valid idempotency_key required")
    if isinstance(payload.get("line"), bool) or isinstance(payload.get("stake"), bool):
        raise HTTPException(status_code=400, detail="line and stake must be numeric")
    try:
        line = float(payload.get("line"))
        stake = float(payload.get("stake"))
    except (TypeError, ValueError):
        raise HTTPException(status_code=400, detail="line and stake must be numeric")
    if not math.isfinite(line) or line <= 0:
        raise HTTPException(status_code=400, detail="invalid total line")
    if not math.isfinite(stake) or stake <= 0:
        raise HTTPException(status_code=400, detail="invalid stake")
    unit = store.get_unit_price()
    if unit is None or unit <= 0:
        raise HTTPException(status_code=409, detail="configured unit is unavailable")
    if unit < cfg.min_unit_price or unit > cfg.max_unit_price:
        raise HTTPException(status_code=409, detail="configured unit is outside the server limit")
    # "1 unit" is the variable amount (unit_price), not a ceiling (operator
    # ruling 2026-11-26).  The manual stake may be several units; the money
    # bound is the same per-bet maximum the executor enforces.
    if cfg.max_stake_per_bet is None:
        raise HTTPException(status_code=409,
                            detail="per-bet maximum is not configured")
    if stake > cfg.max_stake_per_bet:
        raise HTTPException(status_code=400,
                            detail="stake exceeds the per-bet maximum")
    units = stake / unit

    # Resolve a prior logical request before checking current market
    # freshness: a lost HTTP response must return its ledger outcome, never
    # create a second wager or turn an UNKNOWN into a resubmission.
    idem = "manual:" + key
    existing = store.get_by_idempotency(idem)
    if existing:
        same = (existing.get("game_id") == game_id
                and existing.get("selection") == direction
                and existing.get("market") == market
                and math.isclose(float(existing.get("price") or 0), line,
                                 abs_tol=0.0001)
                and math.isclose(float(existing.get("stake_amount") or 0), stake,
                                 abs_tol=0.0001))
        if not same:
            raise HTTPException(status_code=409,
                                detail="idempotency key reused for a different wager")
        return {"execution": _public_execution(existing), "duplicate": True}

    game = next((g for g in _current_games()
                 if str(g.get("game_id")) == game_id), None)
    if game is None:
        raise HTTPException(status_code=404, detail="canonical game not found")
    proj, observed = game.get("projector") or {}, game.get("market") or {}
    live_line = proj.get("live_total_line")
    if live_line is None:
        live_line = observed.get("total_line")
    freshness = proj.get("market_status") or observed.get("market_status")
    if game.get("live") is not True or freshness != "LIVE" or live_line is None:
        raise HTTPException(status_code=409, detail="live Total market unavailable or expired")
    if not math.isclose(float(live_line), line, rel_tol=0.0, abs_tol=0.0001):
        raise HTTPException(status_code=409, detail="requested line is not the current observed Total")

    # ── canonical Auto-Bet command gate (gap G-07) ────────────────────
    # An alert-driven UNDER command (the active-alert card's PLACE BET) is
    # routed through the ONE shared validator the AUTONOMOUS path uses
    # (blm_v4/betting/command.py), so manual and autonomous can never
    # diverge.  IMPLEMENTED but deliberately NOT ARMED until every
    # Production Wiring Gate passes and the operator authorizes the flip
    # (see the module docstring).  While disarmed this block is skipped and
    # the legacy contract above is byte-for-byte unchanged.
    if _command.WIRED_INTO_PRODUCTION and direction == "UNDER" \
            and game.get("under_alert"):
        cmd = _command.manual_command(
            game, mode=_stake.PRODUCTION_AUTO_BET, unit_size=unit,
            authorized=True, authorized_by="manual_ui",
            idempotency_key=idem)
        if cmd["decision"] != _command.ALLOW:
            raise HTTPException(status_code=409,
                                detail=f"command rejected: {cmd['reason']}")

    execution_id = "bet-" + hashlib.sha256(idem.encode("utf-8")).hexdigest()[:20]
    alert_id = f"manual:{key}"
    rec = {
        "execution_id": execution_id, "idempotency_key": idem,
        "game_id": game_id, "alert_id": alert_id, "checkpoint": "MANUAL",
        "market": market, "selection": direction, "triggered_line": line,
        "price": line, "unit_price": unit, "stake_units": units,
        "stake_amount": stake, "requested_amount": stake,
        "unit_limit": unit, "simulated_amount": stake if cfg.dry_run else None,
        "status": "PENDING",
    }
    claimed, _ = store.claim(rec)
    if not claimed:
        existing = store.get_by_idempotency(idem)
        if not (existing and existing.get("game_id") == game_id
                and existing.get("selection") == direction
                and existing.get("market") == market
                and math.isclose(float(existing.get("price") or 0), line,
                                 abs_tol=0.0001)
                and math.isclose(float(existing.get("stake_amount") or 0), stake,
                                 abs_tol=0.0001)):
            raise HTTPException(status_code=409,
                                detail="idempotency key reused for a different wager")
        return {"execution": _public_execution(existing), "duplicate": True}
    # ── one-shot manual authorization (REAL_MONEY_TEST; global OFF only) ──
    # With the global AUTO-BET switch OFF, ONE manual request may execute by
    # presenting a server-issued, single-use token bound to this exact
    # game/market/direction/stake/currency.  The token is consumed HERE — on
    # the valid execution request, BEFORE the provider — so max_attempts=1 /
    # retries=0 hold even if the downstream bookmaker submission later fails.
    # Without a token the OFF behaviour is unchanged (BLOCKED/GLOBAL_KILL_SWITCH).
    # With the global switch ON the token is not consulted at all.
    global_enabled = store.is_enabled()
    authorization = None
    if not global_enabled:
        raw_token = payload.get("authorization")
        if not (isinstance(raw_token, str) and raw_token.strip()):
            store.update_status(execution_id, "BLOCKED",
                                error_code="GLOBAL_KILL_SWITCH",
                                error_message="global betting kill switch is OFF",
                                rejection_reason="GLOBAL_KILL_SWITCH")
            return {"execution": _public_execution(
                        store.get_execution(execution_id)), "duplicate": False}
        if not store.consume_manual_authorization(
                raw_token, execution_id=execution_id, game_id=game_id,
                market=market, direction=direction, stake=stake,
                currency="ZAR"):
            store.update_status(execution_id, "BLOCKED",
                                error_code="MANUAL_AUTHORIZATION_INVALID",
                                error_message=(
                                    "manual authorization token is invalid, "
                                    "expired, already used, or does not match "
                                    "this wager"),
                                rejection_reason="MANUAL_AUTHORIZATION_INVALID")
            store.audit("manual_authorization_rejected",
                        execution_id=execution_id,
                        reason="invalid_or_binding_mismatch",
                        details={"game_id": game_id, "market": market,
                                 "direction": direction, "stake": stake,
                                 "currency": "ZAR"})
            return {"execution": _public_execution(
                        store.get_execution(execution_id)), "duplicate": False}
        authorization = raw_token
        store.audit("manual_authorization_consumed",
                    execution_id=execution_id, reason="manual_one_shot",
                    details={"game_id": game_id, "market": market,
                             "direction": direction, "stake": stake,
                             "currency": "ZAR"})
    candidate = {**rec, "idempotency_key": idem}
    outcome = execute(candidate, cfg=cfg, store=store,
                      provider=provider_from_config(cfg),
                      authorization=authorization)
    return {"execution": _public_execution(store.get_execution(execution_id)),
            "duplicate": False, "result": outcome}


@router.post("/restart")
def betting_restart() -> dict:
    """OPERATOR RESTART BUTTON (directive 2026-11-26).

    Restarts the ``blm-server`` unit.  Three guards, because a restart is the one
    button that can strand live money:

    * REFUSED while an execution is PENDING or SUBMITTING — a restart in that
      window orphans a submission the provider may still accept.
    * REFUSED inside a 120 s cooldown, so an impatient double-click cannot become
      a restart loop on a live collector.
    * AUDITED before the restart is issued; the audit row is the only evidence
      that survives the process that wrote it.

    The restart itself is issued DETACHED: this process is about to be killed by
    the unit manager, so a blocking call would be cut off mid-restart.
    """
    store, cfg = _require()
    now = datetime.now(timezone.utc)
    last = store.get_config("last_restart_utc", "")
    if last:
        try:
            age = (now - datetime.fromisoformat(last.replace("Z", "+00:00"))).total_seconds()
        except ValueError:
            age = None
        if age is not None and age < 120:
            raise HTTPException(status_code=429, detail="restart_cooldown")
    counts = store.today_status_counts().get("counts", {}) or {}
    in_flight = int(counts.get("PENDING", 0)) + int(counts.get("SUBMITTING", 0))
    if in_flight:
        raise HTTPException(status_code=409,
                            detail=f"{in_flight} executions in flight — restart refused")
    store.set_config("last_restart_utc", now.strftime("%Y-%m-%dT%H:%M:%SZ"))
    store.audit("operator_restart", reason="frontend",
                details={"dry_run": cfg.dry_run})
    subprocess.Popen(["systemctl", "--user", "restart", "blm-server"],
                     start_new_session=True, close_fds=True)
    return {"restarting": True, "requested_at": now.strftime("%Y-%m-%dT%H:%M:%SZ")}


@router.post("/settings")
def betting_settings(payload: dict) -> dict:
    """Update frontend-settable settings: the kill switch and unit price.

    Server-side validation only (§6) — the frontend can never set a
    value outside the configured bounds, and can never touch limits or
    dry-run mode.
    """
    store, cfg = _require()
    if not isinstance(payload, dict):
        raise HTTPException(status_code=400, detail="invalid payload")

    if "auto_betting" in payload:
        wanted = payload["auto_betting"]
        if wanted not in ("ON", "OFF", True, False):
            raise HTTPException(status_code=400,
                                detail="auto_betting must be ON or OFF")
        enable = wanted in ("ON", True)
        if enable:
            # enabling requires a valid unit price to already be set —
            # a switch with no stake semantics must not arm (§9)
            if store.get_unit_price() is None:
                raise HTTPException(
                    status_code=400,
                    detail="set a valid unit price before enabling")
        store.set_config("auto_betting_enabled", "true" if enable
                         else "false")
        store.audit("kill_switch", reason="frontend",
                    details={"enabled": enable, "dry_run": cfg.dry_run})

    if "market_heat" in payload:
        # The MARKET-HEAT operator switch (2026-11-16).  This is a POLICY
        # control, not a bet: it never places or resizes anything, and every
        # other gate (limits, kill switch, price floor, line age) is untouched.
        wanted = payload["market_heat"]
        if wanted not in ("ON", "OFF", True, False):
            raise HTTPException(status_code=400,
                                detail="market_heat must be ON or OFF")
        heat_on = wanted in ("ON", True)
        store.set_config(market_heat.SWITCH_KEY,
                         "true" if heat_on else "false")
        market_heat.apply_override(heat_on)
        store.audit("market_heat_switch", reason="frontend",
                    details={"enabled": heat_on, "dry_run": cfg.dry_run})

    if "cohort_mode" in payload:
        # COHORT SELECTOR: STRENGTH / Z_ONLY / BOTH.  A policy flip only;
        # it never places a bet or changes any limit.  Strict validation —
        # junk is a 400 and the persisted row is untouched.  Audited.
        wanted = _cohort.normalize(payload["cohort_mode"])
        if wanted is None:
            raise HTTPException(
                status_code=400,
                detail=f"cohort_mode must be one of {list(_cohort.VALID)}")
        store.set_config(_cohort.MODE_KEY, wanted)
        _cohort.apply_override(wanted)
        store.audit("cohort_mode_switch", reason="frontend",
                    details={"mode": wanted, "dry_run": cfg.dry_run})

    if "cohort_layer" in payload:
        # INDEPENDENT OVERLAY: {layer, enabled?, units?}.  Policy only —
        # never places/resizes a bet here; the unit takes effect on the next
        # pass through the qualification block.  Strict validation + audit.
        raw = payload["cohort_layer"]
        if not isinstance(raw, dict):
            raise HTTPException(status_code=400,
                                detail="cohort_layer must be an object")
        layer = raw.get("layer")
        if layer not in _cohort.LAYERS:
            raise HTTPException(
                status_code=400,
                detail=f"cohort_layer.layer must be one of {list(_cohort.LAYERS)}")
        details = {"layer": layer, "dry_run": cfg.dry_run}
        if "enabled" in raw:
            val = raw["enabled"]
            if val not in ("ON", "OFF", True, False):
                raise HTTPException(status_code=400,
                                    detail="enabled must be ON or OFF")
            on = val in ("ON", True)
            store.set_config(_cohort.layer_enabled_key(layer),
                             "true" if on else "false")
            details["enabled"] = on
        if "units" in raw:
            val = raw["units"]
            if isinstance(val, bool) or not isinstance(val, (int, float)):
                raise HTTPException(status_code=400,
                                    detail="units must be a number")
            try:
                number = float(val)
            except (TypeError, ValueError):
                raise HTTPException(status_code=400,
                                    detail="units must be a number")
            if not math.isfinite(number) or number <= 0:
                raise HTTPException(status_code=400,
                                    detail="units must be positive")
            store.set_config(_cohort.layer_units_key(layer), str(number))
            details["units"] = number
        store.audit("cohort_layer_switch", reason="frontend", details=details)

    if "ladder_wins" in payload:
        raw = payload["ladder_wins"]
        if isinstance(raw, bool) or not isinstance(raw, (int, float)):
            raise HTTPException(status_code=400,
                                detail="ladder_wins must be a number")
        try:
            v = int(raw)
        except (TypeError, ValueError):
            raise HTTPException(status_code=400,
                                detail="ladder_wins must be a number")
        if v not in _ladder.DEPTHS:
            raise HTTPException(
                status_code=400,
                detail=f"ladder_wins must be one of {list(_ladder.DEPTHS)} "
                       f"(0 = off)")
        store.set_config("ladder_wins", str(v))
        store.audit("ladder_wins", details={"ladder_wins": v,
                                           "step_units": _ladder.step_units()})

    if "unit_price" in payload:
        raw = payload["unit_price"]
        # reject bools, strings-with-garbage, NaN/inf, zero, negatives,
        # and out-of-range values — everything malformed (§6)
        if isinstance(raw, bool) or not isinstance(raw, (int, float)):
            raise HTTPException(status_code=400,
                                detail="unit_price must be a number")
        try:
            v = float(raw)
        except (TypeError, ValueError):
            raise HTTPException(status_code=400,
                                detail="unit_price must be a number")
        if not math.isfinite(v) or v <= 0:
            raise HTTPException(status_code=400,
                                detail="unit_price must be positive")
        if v < cfg.min_unit_price or v > cfg.max_unit_price:
            raise HTTPException(
                status_code=400,
                detail=f"unit_price outside permitted range "
                       f"[{cfg.min_unit_price}, {cfg.max_unit_price}]")
        store.set_unit_price(round(v, 2))
        store.audit("unit_price", details={"unit_price": round(v, 2)})

    return betting_status()
