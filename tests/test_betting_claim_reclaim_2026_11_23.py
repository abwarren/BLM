"""Bounded re-claim of transient, money-free refusals (2026-11-23).

The ledger's idempotency key is what stops a second bet on the same
opportunity, and it is TERMINAL by design.  That was right for money
outcomes and wrong for blindness: an ACCOUNT_MISMATCH 86 ms after the claim
burned the checkpoint for the rest of the match, and no code path could
re-open it.

The rule pinned here:

  * a key left BLOCKED/FAILED by a refusal that never reached the book
    (``ACCOUNT_MISMATCH``, ``PROVIDER_UNAVAILABLE``) is re-opened IN PLACE,
    up to ``CLAIM_ATTEMPTS_MAX`` total claims;
  * everything else — kill switch, limits, ambiguity, a rejection — is
    untouched and stays terminal;
  * ``attempts_today`` (the stale-retry BUDGET) does not count a refusal
    that never reached the provider, while ``ledger_rows_today`` (the
    ``#rN`` NUMBERING) still does.

HARD BOUNDARY: no browser, no network, no credentials.
"""
from __future__ import annotations

from datetime import datetime, timezone

import pytest

from blm_v4.betting.config import BettingConfig
from blm_v4.betting.executor import CLAIM_ATTEMPTS_MAX, evaluate
from blm_v4.betting.store import KEY_AUTO_ENABLED, BettingStore

TRANSIENT = ("ACCOUNT_MISMATCH", "PROVIDER_UNAVAILABLE")


@pytest.fixture
def store(tmp_path):
    s = BettingStore(str(tmp_path / "blm_betting_claim.db"))
    s.set_unit_price(2.0)
    s.set_config(KEY_AUTO_ENABLED, "true")
    return s


@pytest.fixture
def cfg():
    return BettingConfig(dry_run=True, max_stake_per_bet=10.0,
                         max_bets_per_day=50, max_daily_exposure=100.0,
                         stake_units=1.0)


def _game(game_id="CLAIM-GAME-1") -> dict:
    now = datetime.now(timezone.utc)
    return {
        "game_id": game_id, "live": True, "live_reason": None,
        "status": "live",
        "under_alert": {"active": True, "checkpoint": 75,
                        "trigger_line": 180.5},
        "under_alert_eligibility": {"eligible": True,
                                    "reason": "market_live"},
        "market": {"total_line": 180.5, "market_status": "LIVE"},
        "projector": {
            "required_pts_per_min": 5.0, "progress_pct": 88.0,
            "actual_pts_per_min": 4.0,
            "captured_at": now.strftime("%Y-%m-%dT%H:%M:%S.%fZ"),
            "market_status": "LIVE"},
    }


class _Provider:
    """Identity reads as configured (the dry-run guard does not apply)."""

    requires_account_identity = True
    authenticated_account_id = "ACCT-A"
    configured_account_id = "ACCT-A"


def _rec(ik="CLAIM-GAME-1|75|CLAIM-GAME-1|75", execution_id="bet-1"):
    return {"execution_id": execution_id, "idempotency_key": ik,
            "game_id": "CLAIM-GAME-1", "alert_id": "CLAIM-GAME-1|75",
            "checkpoint": "75", "triggered_line": 180.5, "price": 2.0,
            "unit_price": 2.0, "stake_units": 1.0, "stake_amount": 2.0,
            "status": "PENDING"}


# ── store semantics ──────────────────────────────────────────────────


def test_the_first_claim_takes_the_slot(store):
    claimed, row = store.claim(_rec(), reclaimable=TRANSIENT)
    assert claimed is True
    assert row["claim_attempts"] == 1
    assert row["status"] == "PENDING"


def test_a_key_is_terminal_without_an_allow_list(store):
    store.claim(_rec(), reclaimable=TRANSIENT)
    store.update_status("bet-1", "BLOCKED", error_code="ACCOUNT_MISMATCH")

    claimed, row = store.claim(_rec())          # no reclaimable= → old rule
    assert claimed is False
    assert row["status"] == "BLOCKED"


def test_a_money_free_block_is_reopened_in_place(store):
    store.claim(_rec(), reclaimable=TRANSIENT)
    store.update_status("bet-1", "BLOCKED", error_code="ACCOUNT_MISMATCH",
                        error_message="authenticated account 'X' is not a "
                                      "configured account (ACCT-A)",
                        rejection_reason="ACCOUNT_MISMATCH")

    claimed, row = store.claim(_rec(), reclaimable=TRANSIENT)
    assert claimed is True
    assert row["execution_id"] == "bet-1"       # same row, same audit trail
    assert row["status"] == "PENDING"
    assert row["error_code"] is None
    assert row["rejection_reason"] is None
    assert row["claim_attempts"] == 2


def test_an_unreachable_provider_block_is_reopened_too(store):
    store.claim(_rec(), reclaimable=TRANSIENT)
    store.update_status("bet-1", "FAILED", error_code="PROVIDER_UNAVAILABLE")

    claimed, _ = store.claim(_rec(), reclaimable=TRANSIENT)
    assert claimed is True


@pytest.mark.parametrize("status,code", [
    ("BLOCKED", "GLOBAL_KILL_SWITCH"),
    ("FAILED", "DAILY_LIMIT"),
    ("FAILED", "PROVIDER_RESPONSE_INVALID"),
    ("REJECTED", None),
    ("UNKNOWN", "PROVIDER_AMBIGUOUS"),
])
def test_everything_else_stays_terminal(store, status, code):
    store.claim(_rec(), reclaimable=TRANSIENT)
    store.update_status("bet-1", status, error_code=code)

    claimed, row = store.claim(_rec(), reclaimable=TRANSIENT)
    assert claimed is False
    assert row["status"] == status


def test_the_reclaim_is_bounded(store):
    store.claim(_rec(), reclaimable=TRANSIENT)
    for expected in range(2, CLAIM_ATTEMPTS_MAX + 1):
        store.update_status("bet-1", "BLOCKED", error_code="ACCOUNT_MISMATCH")
        claimed, row = store.claim(_rec(), reclaimable=TRANSIENT)
        assert claimed is True
        assert row["claim_attempts"] == expected

    store.update_status("bet-1", "BLOCKED", error_code="ACCOUNT_MISMATCH")
    claimed, row = store.claim(_rec(), reclaimable=TRANSIENT)
    assert claimed is False                     # permanently blind → terminal
    assert row["claim_attempts"] == CLAIM_ATTEMPTS_MAX


# ── the budget vs the numbering ──────────────────────────────────────


def test_a_pre_submit_refusal_spends_no_retry_budget(store):
    store.claim(_rec(), reclaimable=TRANSIENT)
    store.update_status("bet-1", "BLOCKED", error_code="ACCOUNT_MISMATCH")

    assert store.attempts_today("CLAIM-GAME-1") == 0     # budget untouched
    assert store.ledger_rows_today("CLAIM-GAME-1") == 1  # numbering advanced


def test_a_submitted_row_does_spend_the_budget(store):
    store.claim(_rec(), reclaimable=TRANSIENT)
    store.update_status("bet-1", "SUBMITTED")

    assert store.attempts_today("CLAIM-GAME-1") == 1


# ── end to end through the executor ──────────────────────────────────


def test_a_blind_block_no_longer_burns_the_checkpoint(store, cfg):
    first = evaluate(_game(), cfg=cfg, store=store, enabled=True,
                     unit_price=2.0, stats=store.today_stats(),
                     provider=_Provider())
    assert first["decision"] == "WOULD_BET"
    execution_id = first["candidate"]["execution_id"]
    store.update_status(execution_id, "BLOCKED",
                        error_code="ACCOUNT_MISMATCH",
                        rejection_reason="ACCOUNT_MISMATCH")

    again = evaluate(_game(), cfg=cfg, store=store, enabled=True,
                     unit_price=2.0, stats=store.today_stats(),
                     provider=_Provider())

    assert again["decision"] == "WOULD_BET"      # the checkpoint is still live
    assert again["candidate"]["execution_id"] == execution_id
    assert store.get_execution(execution_id)["claim_attempts"] == 2


def test_the_cap_holds_through_the_executor(store, cfg):
    res = evaluate(_game(), cfg=cfg, store=store, enabled=True,
                   unit_price=2.0, stats=store.today_stats(),
                   provider=_Provider())
    execution_id = res["candidate"]["execution_id"]

    for _ in range(CLAIM_ATTEMPTS_MAX - 1):
        store.update_status(execution_id, "BLOCKED",
                            error_code="ACCOUNT_MISMATCH")
        res = evaluate(_game(), cfg=cfg, store=store, enabled=True,
                       unit_price=2.0, stats=store.today_stats(),
                       provider=_Provider())
        assert res["decision"] == "WOULD_BET"

    store.update_status(execution_id, "BLOCKED", error_code="ACCOUNT_MISMATCH")
    exhausted = evaluate(_game(), cfg=cfg, store=store, enabled=True,
                         unit_price=2.0, stats=store.today_stats(),
                         provider=_Provider())
    assert exhausted["decision"] == "NO_BET"
    assert exhausted["reason"] == "duplicate_execution"
