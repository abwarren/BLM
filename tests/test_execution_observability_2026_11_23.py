"""Observability + pre-claim identity probe (operator directives 2026-11-23).

Three behaviours are pinned here:

  1. PRE-CLAIM identity probe — a blind read must cost one pass, not the
     game.  The claim is terminal once taken, so the identity is checked
     BEFORE it; a wrong account produces NO_BET with no ledger row at all.
     The submission-boundary guard in ``execute()`` is unchanged and stays
     the authority on whether money moves.
  2. PER-STAGE timing — each execution attempt reports how long navigate,
     market resolution, click, verify and stake actually took.
  3. WATCHDOG — two consecutive blind probes raise exactly one alarm, and a
     recovery clears it.

HARD BOUNDARY: no browser, no network, no credentials.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from blm_v4.betting.config import BettingConfig
from blm_v4.betting.executor import evaluate
from blm_v4.betting.store import KEY_AUTO_ENABLED, BettingStore
from blm_v4.betting.watchdog import ProviderWatchdog
from blm_v4.timing import StageTimer

# ── fixtures ─────────────────────────────────────────────────────────


@pytest.fixture
def store(tmp_path):
    s = BettingStore(str(tmp_path / "blm_betting_obs.db"))
    s.set_unit_price(2.0)
    s.set_config(KEY_AUTO_ENABLED, "true")
    return s


@pytest.fixture
def cfg():
    return BettingConfig(dry_run=True, max_stake_per_bet=10.0,
                         max_bets_per_day=50, max_daily_exposure=100.0,
                         stake_units=1.0)


def _qualifying_game(game_id="OBS-GAME-1") -> dict:
    now = datetime.now(timezone.utc)
    return {
        "game_id": game_id,
        "live": True,
        "live_reason": None,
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


class _IdentityProvider:
    """The minimum the account guard reads."""

    requires_account_identity = True

    def __init__(self, authenticated, configured):
        self.authenticated_account_id = authenticated
        self.configured_account_id = configured


def _evaluate(store, cfg, provider):
    return evaluate(_qualifying_game(), cfg=cfg, store=store,
                    enabled=True, unit_price=2.0,
                    stats=store.today_stats(), provider=provider)


# ── 1. pre-claim identity probe ──────────────────────────────────────


def test_a_wrong_account_is_refused_before_any_claim(store, cfg):
    res = _evaluate(store, cfg, _IdentityProvider("ACCT-A", "ACCT-B"))

    assert res["decision"] == "NO_BET"
    assert res["reason"] == "account_unverified"
    assert res["candidate"] is None
    # THE point: nothing was written, so the checkpoint is still available
    assert store.attempts_today("OBS-GAME-1") == 0
    assert store.latest_for_game("OBS-GAME-1") is None


def test_a_verified_account_still_claims_and_decides(store, cfg):
    res = _evaluate(store, cfg, _IdentityProvider("ACCT-A", "ACCT-A"))

    assert res["decision"] == "WOULD_BET"
    assert store.attempts_today("OBS-GAME-1") == 1


def test_an_unreadable_identity_is_refused_before_any_claim(store, cfg):
    res = _evaluate(store, cfg, _IdentityProvider(None, "ACCT-A"))

    assert res["decision"] == "NO_BET"
    assert res["reason"] == "account_unverified"
    assert store.attempts_today("OBS-GAME-1") == 0


def test_a_raising_probe_is_not_a_pass(store, cfg):
    class _Boom:
        requires_account_identity = True
        configured_account_id = "ACCT-A"

        @property
        def authenticated_account_id(self):
            raise RuntimeError("page crashed")

    res = _evaluate(store, cfg, _Boom())
    assert res["decision"] == "NO_BET"
    assert store.attempts_today("OBS-GAME-1") == 0


def test_callers_without_a_provider_keep_the_old_behaviour(store, cfg):
    """The /state preview and every existing test call evaluate() bare."""
    res = _evaluate(store, cfg, None)

    assert res["decision"] == "WOULD_BET"
    assert store.attempts_today("OBS-GAME-1") == 1


# ── 2. per-stage timing ──────────────────────────────────────────────


def test_stage_timer_accumulates_repeated_stages_and_totals():
    # start + three marks + one read for the snapshot total
    ticks = iter([0.0, 0.010, 0.030, 0.045, 0.050])    # seconds
    t = StageTimer(clock=lambda: next(ticks))
    assert round(t.mark("navigate"), 1) == 10.0
    assert round(t.mark("market"), 1) == 20.0
    assert round(t.mark("navigate"), 1) == 15.0        # retry accumulates
    snap = t.snapshot()
    assert snap["navigate"] == 25.0
    assert snap["market"] == 20.0
    assert snap["marks"] == 3
    assert snap["total"] == 50.0


def test_the_gate_reports_every_stage_it_ran(monkeypatch):
    from blm_v4.execution import betslip_verifier
    from blm_v4.betting.provider import PokerBetBrowserProvider

    monkeypatch.setattr(betslip_verifier, "verify_leg_in_betslip",
                        lambda *a, **k: _Verified())

    provider = PokerBetBrowserProvider(adapter=RecordingAdapter(),
                                       bridge=StaticBridge())
    out = provider.submit(execution_id="obs-1", game_id="OBS-GAME-1",
                          alert_id="OBS-GAME-1|75", selection="UNDER",
                          price=2.0, stake_amount=10.0)

    assert out["status"] == "ACCEPTED"
    timings = out["timings"]
    for stage in ("navigate", "market", "click", "verify", "stake"):
        assert stage in timings, f"{stage} was not timed"
    assert timings["total"] >= 0
    assert timings["marks"] >= 5


class _Verified:
    outcome = "VERIFIED"


class StaticBridge:
    """Resolves a fixed live market; no browser involved."""

    def observe(self, command):
        from blm_v4.execution.adapter import MarketObservation
        return MarketObservation(event=str(command.get("event") or ""),
                                 market="TOTAL", position="UNDER",
                                 line=180.5, price=2.0)


class RecordingAdapter:
    """Records the calls the gate makes; exposes no browser/page handles so
    ``_transport_usable()`` keeps the injected bridge."""

    def __init__(self):
        self.clicks = 0
        self.prepared = []

    def click_selection(self, obs):
        self.clicks += 1
        return True

    def prepare_submit(self, stake_amount, obs):
        self.prepared.append(stake_amount)
        return {"ready": True, "reason": "verified", "line": obs.line,
                "price": obs.price}


# ── 3. the watchdog ──────────────────────────────────────────────────


class _WatchProvider:
    requires_account_identity = True

    def __init__(self, account="ACCT-A", balance=250.0):
        self._account = account
        self._balance = balance

    @property
    def authenticated_account_id(self):
        return self._account

    def account_balance(self):
        return self._balance


class _Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


def _watchdog(provider, **kw):
    alerts, recovers = [], []
    clock = _Clock()
    wd = ProviderWatchdog(provider, clock=clock,
                          on_alert=alerts.append,
                          on_recover=recovers.append, **kw)
    return wd, alerts, recovers, clock


def test_one_failure_is_quiet_and_two_alert_exactly_once():
    wd, alerts, _, _ = _watchdog(_WatchProvider(account=None))

    assert wd.run_once() is False
    assert alerts == []                       # one slow read is not an alarm
    assert wd.run_once() is False
    assert len(alerts) == 1
    assert alerts[0]["failures"] == 2
    assert "account_unreadable" in alerts[0]["problems"]

    assert wd.run_once() is False             # stays blind: no repeat alarm
    assert len(alerts) == 1
    assert wd.status()["consecutive_failures"] == 3
    assert wd.status()["alerting"] is True


def test_recovery_clears_the_streak_and_reports_the_blind_window():
    provider = _WatchProvider(account=None)
    wd, alerts, recovers, clock = _watchdog(provider)
    wd.run_once()
    clock.now += 2.0
    wd.run_once()
    clock.now += 3.0
    provider._account = "ACCT-A"

    assert wd.run_once() is True
    assert len(alerts) == 1
    assert len(recovers) == 1
    assert recovers[0]["blind_s"] == 5.0
    assert wd.status()["healthy"] is True
    assert wd.status()["account"] == "ACCT-A"


def test_an_unreadable_balance_alone_counts_as_blind():
    wd, alerts, _, _ = _watchdog(_WatchProvider(balance=None))
    wd.run_once()
    wd.run_once()
    assert len(alerts) == 1
    assert alerts[0]["problems"] == ["balance_unreadable"]


def test_a_provider_with_no_probe_surface_never_alarms():
    """DryRunProvider has neither capability: silence, not a false alarm."""

    class _Dry:
        pass

    wd, alerts, _, _ = _watchdog(_Dry())
    for _ in range(5):
        assert wd.run_once() is True
    assert alerts == []
    assert wd.status()["healthy"] is True
