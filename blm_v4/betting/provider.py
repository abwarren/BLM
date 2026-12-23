"""Betting execution providers.

A provider submits ONE bet and reports an HONEST outcome (§5):

    SUBMITTED   the request reached the provider; outcome not yet known
    ACCEPTED    the provider confirmed the bet
    REJECTED    the provider definitively refused (insufficient funds,
                market closed, ...) — no money moved
    FAILED      the request definitively failed before/at the provider —
                no bet exists
    UNKNOWN     the outcome could not be determined (timeout, ambiguous
                response, connection dropped mid-flight) — money MAY be
                in play; the ledger keeps UNKNOWN and the risk limits
                keep counting it

``DryRunProvider`` (the DEFAULT and current mode): performs everything
except the real submission — market checks, stake calculation, decision
and ledger writes — then reports ACCEPTED with a dry-run reference.
Nothing reaches the sportsbook; no credentials are read.

``PokerBetProvider``: the real-money implementation STUB.  It is
deliberately not operational: the transport (login/session) is a
placeholder that raises ``ProviderUnavailable``, so even with
``BETTING_DRY_RUN=false`` the fail-safe path yields FAILED/UNKNOWN —
never a silent half-integration.  Credential policy: the username and
password are read from the environment at call time and held ONLY in
local variables inside the request — never logged, never returned, never
persisted.  This module contains no credential values.
"""
from __future__ import annotations

import os
import threading
import time
import uuid
from abc import ABC, abstractmethod
from typing import Any, Optional

from blm_v4.betting.config import credentials_present

logger = None


def _log():
    """The betting logger, resolved lazily so importing this module never
    depends on the telemetry stack (tests import the provider directly)."""
    global logger
    if logger is None:
        try:
            from blm_v2.telemetry.logging import get_logger
            logger = get_logger("betting_provider")
        except Exception:
            logger = False
    return logger or None


class ProviderUnavailable(Exception):
    """The provider cannot be reached / authenticated — the executor
    maps this to FAILED (definitive local failure, no bet placed)."""


class ProviderAmbiguous(Exception):
    """The provider's response could not be interpreted — the executor
    maps this to UNKNOWN (money may be in play)."""


def _new_execution_id() -> str:
    return f"bet-{uuid.uuid4().hex[:20]}"


class BetProvider(ABC):
    """One bet, one honest answer."""

    name: str = "abstract"

    @abstractmethod
    def submit(self, *, execution_id: str, game_id: str, alert_id: str,
               selection: str, price: Optional[float],
               stake_amount: float, market: str = "TOTAL",
               line: Optional[float] = None) -> dict:
        """Submit one bet.  Returns ``{"status": ..., "provider_ref":
        ..., "error_code": ..., "error_message": ...}`` with status in
        SUBMITTED / ACCEPTED / REJECTED / FAILED / UNKNOWN."""


class DryRunProvider(BetProvider):
    """DRY_RUN=true (the shipped default): the full decision and stake
    calculation run, the ledger records the would-be bet, and NOTHING is
    submitted.  No credentials are read, no network call is made."""

    name = "dry_run"

    def submit(self, *, execution_id: str, game_id: str, alert_id: str,
               selection: str, price: Optional[float],
               stake_amount: float, market: str = "TOTAL",
               line: Optional[float] = None) -> dict:
        return {"status": "ACCEPTED",
                "provider_ref": f"dryrun-{execution_id}",
                "error_code": None,
                "error_message": "DRY_RUN — no real bet submitted"}


class PokerBetProvider(BetProvider):
    """The real-money provider — INTENTIONALLY INERT (stub).

    The submission path is a placeholder: it performs the credential
    presence check and then raises ``ProviderUnavailable``.  Wiring the
    real transport later (login/session/placement endpoint) requires
    code, not configuration alone — so live betting cannot be enabled by
    accident through an env var.
    """

    name = "pokerbet"

    def __init__(self, base_url: str, timeout_s: float = 20.0):
        self.base_url = base_url.rstrip("/")
        self.timeout_s = timeout_s

    def _credentials(self) -> tuple[str, str]:
        """Read credentials from the environment at call time.  The
        values stay in these locals only — never logged, never stored."""
        user = os.environ.get("POKERBET_USERNAME", "").strip()
        pw = os.environ.get("POKERBET_PASSWORD", "")
        if not user or not pw:
            raise ProviderUnavailable(
                "provider credentials not configured (env)")
        return user, pw

    def submit(self, *, execution_id: str, game_id: str, alert_id: str,
               selection: str, price: Optional[float],
               stake_amount: float, market: str = "TOTAL",
               line: Optional[float] = None) -> dict:
        # Credential presence check (values never leave this method).
        self._credentials()
        # ── STUB: the real transport is intentionally not implemented.
        # Any attempt to run live mode today fails SAFE: the executor
        # records FAILED (definitive — no bet exists) and the audit log
        # explains why.  No partial HTTP call, no ambiguous state.
        raise ProviderUnavailable(
            "live submission not implemented (provider stub; DRY_RUN is "
            "the supported mode)")


def browser_submit_authorized() -> bool:
    """THE SECOND SERVER-SIDE INTERLOCK, read AT THE SUBMISSION BOUNDARY.

    A real browser submission requires BOTH the frontend's AUTO-BET switch
    (the store's kill switch) AND this server-side flag.  Reading the
    environment here — at call time, immediately before the click — means
    the authority can never be baked in when a provider is constructed, so
    a test (or any accidental live-provider invocation) cannot reach a real
    click without an explicit operator opt-in.  Absent/false ⇒ NO BET.

    Only the values ``true``/``1``/``yes``/``on`` (case-insensitive) count.
    """
    return os.environ.get("BETTING_BROWSER_SUBMIT", "").strip().lower() \
        in ("1", "true", "yes", "on")


class PokerBetBrowserProvider(BetProvider):
    """The REAL transport — drives the proven PokerBet DOM execution gate.

    It does NOT decide WHAT to bet (that is the BLM signal) and it never
    weakens the gate.  For one bet request it: resolves the exact live
    game/market offer, selects it with the platform strategy (Cyber pointer /
    BETUAL DOM click — inside the adapter), verifies the betslip leg actually
    shows the pinned line, enters the stake, revalidates the odds and the
    BET NOW control, and reaches GATE_READY.  ONLY with ``live=True`` does it
    click BET NOW; any uncertain post-submit outcome raises
    ``ProviderAmbiguous`` (the executor records UNKNOWN) — never a claimed
    success.  The default is gate-only (no submission).
    """

    name = "pokerbet_browser"

    def __init__(self, *, adapter=None, bridge=None,
                 cdp_url: str = "http://127.0.0.1:9222",
                 db_path: Optional[str] = None, live: bool = False,
                 hydrate_timeout_ms: int = 15000, event_resolver=None,
                 place_budget_s: Optional[float] = None):
        self._adapter = adapter
        self._bridge = bridge
        self._cdp_url = cdp_url
        self._db_path = db_path
        self._live = bool(live)
        self._hydrate = hydrate_timeout_ms
        self._event_resolver = event_resolver
        # None ⇒ the bridge's own default (45 s) applies
        self._place_budget_s = place_budget_s
        # The cached bridge is valid ONLY while its browser and page are
        # alive: a browser relaunch leaves a dead page handle behind and
        # nothing else resets it.  Remember whether we own the adapter (an
        # injected one belongs to the caller) and which thread built the
        # Playwright objects (they are thread-affine).
        self._owns_adapter = adapter is None
        self._wire_thread: Optional[int] = None
        self._rewires = 0
        # Behavioural liveness.  A relaunched browser keeps Playwright's
        # ``connected`` flag, the page handle and the cached URL looking alive,
        # so those probes cannot see a dead attach; what they CANNOT fake is a
        # read that stops returning anything.  Proven-then-blind = dead.
        self._reads_ok = 0            # successful reads since the last _wire
        self._blind_reads = 0         # consecutive unreadable reads since then
        self._last_blind_rewire = float("-inf")
        self._last_wire_error: Optional[str] = None
        # BLM_EXPECTED_ACCOUNT_ID=auto: the account the browser is signed
        # into when the first submission gate runs IS the authorized account.
        # It is pinned here, so a later swap still blocks instead of betting.
        self._pinned_live_account: Optional[str] = None

    # ── game_id → the event label the browser resolves ───────────────
    def _event_label(self, game_id: str) -> str:
        if self._event_resolver is not None:
            try:
                lbl = self._event_resolver(game_id)
                if lbl:
                    return str(lbl)
            except Exception:
                pass
        if self._db_path:
            try:
                import sqlite3
                con = sqlite3.connect(f"file:{self._db_path}?mode=ro",
                                      uri=True)
                row = con.execute(
                    "SELECT home_team, away_team FROM games "
                    "WHERE source_game_id=? ORDER BY last_seen_at DESC "
                    "LIMIT 1", (str(game_id),)).fetchone()
                con.close()
                if row and row[0] and row[1]:
                    return f"{row[0]} vs {row[1]}"
            except Exception:
                pass
        return str(game_id)

    # ── canonical game record for event registration (fail-closed) ───
    def _game_record(self, game_id: str):
        """Read the canonical ``games`` row needed to register the event.

        Returns a tuple ``(source_game_id, home_team, away_team,
        classification, source_url)`` or None when the DB is unreadable or
        the game is unknown.  The caller fails closed on None — the adapter
        registry stays empty and ``find_event()`` returns EVENT_NOT_FOUND.
        """
        if not self._db_path:
            return None
        try:
            import sqlite3
            con = sqlite3.connect(f"file:{self._db_path}?mode=ro",
                                  uri=True)
            try:
                return con.execute(
                    "SELECT source_game_id, home_team, away_team, "
                    "classification, source_url "
                    "FROM games WHERE source_game_id=? "
                    "ORDER BY last_seen_at DESC LIMIT 1",
                    (str(game_id),)).fetchone()
            finally:
                con.close()
        except Exception:
            return None

    def _register_game(self, game_id: str) -> None:
        """Register the candidate game so the DOM adapter can resolve it.

        The registration key is the SAME ``_event_label`` used in the
        command, so the adapter lookup can never drift from the event the
        bridge asks to resolve.  A missing row or unreadable DB leaves the
        registry empty, preserving the existing EVENT_NOT_FOUND fail-closed
        behaviour.
        """
        if self._adapter is None:
            return
        event = self._event_label(str(game_id))
        row = self._game_record(str(game_id))
        if row is None:
            return
        self._adapter.register_game(
            event,
            game_id=str(row[0]),
            home_team=str(row[1] or ""),
            away_team=str(row[2] or ""),
            classification=str(row[3] or ""),
            source_url=str(row[4] or ""),
        )

    # ── lazy wiring (the real CDP browser + PokerBet adapter) ─────────
    #: Consecutive unreadable reads, on a transport that HAS read successfully,
    #: before the transport is treated as dead.  Two, not one: the SPA drops a
    #: single read mid-render and those recover on their own.
    BLIND_READ_LIMIT = 2
    #: At most one blind-read rewire per this many seconds.  An operator who is
    #: genuinely SIGNED OUT also reads None forever; without a cooldown every
    #: pass would pay a full reconnect for it.
    BLIND_REWIRE_COOLDOWN_S = 60.0

    def _note_read(self, ok: bool) -> None:
        """Record whether a live DOM read returned anything."""
        if ok:
            self._reads_ok += 1
            self._blind_reads = 0
            return
        # only a transport that has PROVEN it works can "go blind"; one that
        # never read is a different fault and keeps the old fail-closed path
        if self._reads_ok:
            self._blind_reads += 1

    def _blind_rewire_due(self) -> bool:
        """True when a provably-blind transport has earned a re-attach."""
        if self._blind_reads < self.BLIND_READ_LIMIT:
            return False
        return (time.monotonic() - self._last_blind_rewire
                >= self.BLIND_REWIRE_COOLDOWN_S)

    def _note_wire_failure(self, exc: BaseException) -> None:
        """Log the FIRST failure of a streak, then re-raise at the call site.

        A swallowed connect error is how a dead transport stays invisible for
        hours: every account read returned None and nothing said why (observed
        live 2026-11-24 — 25 h of ``balance: null``).  The message is deduped
        because the guard retries the same read several times per pass.
        """
        msg = f"{type(exc).__name__}: {str(exc)[:200]}"
        if msg == self._last_wire_error:
            return
        self._last_wire_error = msg
        try:
            log = _log()
            if log is not None:
                log.warning("provider_wire_failed", error=msg,
                            rewires=self._rewires)
        except Exception:
            pass

    def _wire(self) -> None:
        try:
            self._wire_inner()
        except Exception as e:
            self._note_wire_failure(e)
            raise
        self._last_wire_error = None

    def _wire_inner(self) -> None:
        if self._bridge is not None:
            if self._transport_usable():
                return
            self._drop_transport(
                reason=("reads went blind" if self._blind_reads
                        >= self.BLIND_READ_LIMIT
                        else "cached browser/page is dead"))
        from blm_v4.execution.pokerbet.browser import CdpBrowser
        from blm_v4.execution.pokerbet.dom import PokerBetDomAdapter
        from blm_v4.execution.browser_bridge import ResolverBrowserBridge
        if self._adapter is None:
            b = CdpBrowser(self._cdp_url).connect()
            self._adapter = PokerBetDomAdapter(b, hydrate_timeout_ms=self._hydrate)
            page = b.page()
            self._adapter._page = page
            # A relaunched browser restores its tabs in an ARBITRARY order and
            # some of them never render the signed-in header (no
            # .balanceAmount) — observed live: the first pokerbet tab was a
            # stale event page with no header while a later tab showed the
            # balance.  Attaching to "the first pokerbet tab" therefore pins the
            # balance to None for the life of the bridge.  Prefer a tab whose
            # balance actually READS; if none does, navigate the attached tab to
            # the live page so it becomes a usable one.
            if self._adapter.read_balance() is None:
                picked = False
                try:
                    pages = list(b.context.pages)
                except Exception:
                    pages = []
                for cand in pages:
                    try:
                        if "pokerbet.co.za" not in (cand.url or ""):
                            continue
                        self._adapter._page = cand
                        if self._adapter.read_balance() is not None:
                            picked = True
                            break
                    except Exception:
                        continue
                if not picked:
                    self._adapter._page = page
                    try:
                        page.goto("https://www.pokerbet.co.za/en/sports/live",
                                  wait_until="domcontentloaded",
                                  timeout=self._hydrate)
                        page.wait_for_timeout(1500)
                    except Exception:
                        pass
        _kw = {}
        if self._place_budget_s is not None:
            _kw["place_budget_s"] = float(self._place_budget_s)
        self._bridge = ResolverBrowserBridge(self._adapter, **_kw)
        self._wire_thread = threading.get_ident()

    def _transport_usable(self) -> bool:
        """True only while the cached bridge's browser AND page are alive.

        The provider holds ONE Playwright connection for the process's life.
        When the browser is relaunched underneath it (crash, snap refresh,
        operator restart) the page handle is dead for good: the balance reads
        None and every submission fails at the transport, so the engine only
        recovers on a server restart.  Probing liveness here lets ``_wire``
        rebuild the connection on the next pass instead.

        Playwright's sync objects are thread-affine — probing them from a
        thread that did not create them raises — so an off-thread caller
        keeps the previous reuse-only behaviour.  Absence of evidence is not
        death: an adapter whose page was never attached is left alone (the
        pre-existing fail-closed path already handles it).
        """
        if self._bridge is None:
            return False
        # Plain integer counters, so this is safe from any thread — and it must
        # be checked BEFORE the thread-affinity bail-out: a blind transport is
        # dead for every caller, not just the one allowed to probe Playwright.
        if self._blind_rewire_due():
            return False
        if self._wire_thread is not None and \
                self._wire_thread != threading.get_ident():
            return True
        browser = getattr(self._adapter, "_browser", None)
        page = getattr(self._adapter, "_page", None)
        try:
            if browser is not None and not browser.connected:
                return False
        except Exception:
            return False
        if page is None:
            return True
        try:
            # a blank / non-pokerbet page can never read a balance or resolve an
            # event: treat it as a dead attach so the next pass rebuilds
            if "pokerbet.co.za" not in (page.url or ""):
                return False
        except Exception:
            return False
        try:
            return not page.is_closed()
        except Exception:
            return False

    def _drop_transport(self, reason: str = "cached browser/page is dead") -> None:
        """Forget a dead bridge (and the browser we attached) so ``_wire``
        re-attaches to whatever process is on the CDP port now."""
        if self._blind_reads >= self.BLIND_READ_LIMIT:
            self._last_blind_rewire = time.monotonic()
        self._reads_ok = 0
        self._blind_reads = 0
        if self._owns_adapter:
            browser = getattr(self._adapter, "_browser", None)
            drop = getattr(browser, "disconnect", None)
            if callable(drop):
                try:
                    drop()
                except Exception:
                    pass
        self._bridge = None
        if self._owns_adapter:
            self._adapter = None
        self._rewires += 1
        try:
            log = _log()
            if log is not None:
                log.warning("provider_transport_rewired", reason=reason,
                            rewires=self._rewires)
        except Exception:
            pass

    def account_balance(self) -> Optional[float]:
        """The signed-in PokerBet account balance (decimal), or None when it
        cannot be read.  R5: the executor stakes the whole balance when it is
        below one unit."""
        try:
            self._wire()
        except Exception:
            return None
        rd = getattr(self._adapter, "read_balance", None)
        if not callable(rd):
            return None
        try:
            value = rd()
        except Exception:
            self._note_read(False)
            return None
        self._note_read(value is not None)
        return value

    # ── ACCOUNT IDENTITY (directive GATE 8) ──────────────────────────
    #: env var naming the account the operator CONFIGURED — a non-secret
    #: id (PokerBet renders it as the profile's account number).
    ACCOUNT_ENV = "BLM_EXPECTED_ACCOUNT_ID"

    #: A BLIND identity read is retried before it is believed.  The SPA
    #: re-renders on navigation, so a single DOM read taken moments after a
    #: claim can see no identity while the account is perfectly signed in
    #: (observed live 2026-11-23: 13 ACCOUNT_MISMATCH blocks in one morning,
    #: each from one read taken ~86 ms after its claim).  Empty reads are
    #: retried; a readable-but-WRONG id is not, because retrying that would
    #: turn a real account swap into a placed bet on the wrong account.
    ACCOUNT_READ_ATTEMPTS = 3
    ACCOUNT_READ_SETTLE_S = 0.5

    @property
    def _auto_live_account(self) -> bool:
        """True when the operator authorized "the account already signed in".

        ``auto`` / ``live`` is an explicit instruction, not a missing value:
        the first readable live identity is pinned and every later submission
        must still match it.  A session swap therefore blocks (and needs a
        restart after the operator signs into the intended account).
        """
        return (os.environ.get(self.ACCOUNT_ENV) or "").strip().lower() \
            in ("auto", "live")

    @property
    def configured_account_ids(self) -> frozenset:
        """EVERY permitted account id (operator may run more than one).

        ``BLM_EXPECTED_ACCOUNT_ID`` accepts a comma/space/semicolon separated
        list — "use either of my accounts".  The browser must be signed into
        one of them; anything else still blocks the bet.  Empty when the
        operator has declared nothing.

        ``auto`` (or ``live``) means "the account currently signed in is the
        one I want": the first readable identity is pinned by
        ``authenticated_account_id`` and returned as the permitted set.
        """
        if self._auto_live_account:
            pinned = getattr(self, "_pinned_live_account", None)
            return frozenset({pinned}) if pinned else frozenset()
        raw = os.environ.get(self.ACCOUNT_ENV) or ""
        for sep in (",", ";", " "):
            raw = raw.replace(sep, " ")
        return frozenset(v for v in raw.split() if v)

    @property
    def configured_account_id(self) -> Optional[str]:
        """The FIRST permitted id (back-compat for single-account callers)."""
        ids = sorted(self.configured_account_ids)
        return ids[0] if ids else None

    @property
    def requires_account_identity(self) -> bool:
        """ON only once the operator has declared the expected account.

        With no configured id there is nothing to compare against and the
        guard would refuse EVERY bet on a rule nobody set; with one set,
        the guard is fail-closed: an unreadable page id blocks the bet
        (BLOCKED / ACCOUNT_MISMATCH) instead of betting blind.
        """
        # auto/live must require identity even BEFORE the first identity is
        # pinned; otherwise an unreadable page would exempt itself from GATE 8.
        return self._auto_live_account or bool(self.configured_account_id)

    def _read_account_once(self) -> Optional[str]:
        """ONE live read of the signed-in account; None means unreadable."""
        try:
            self._wire()
        except Exception:
            return None
        rd = getattr(self._adapter, "read_account_id", None)
        if not callable(rd):
            return None
        try:
            account = rd()
        except Exception:
            self._note_read(False)
            return None
        account = str(account or "").strip() or None
        self._note_read(account is not None)
        return account

    @property
    def authenticated_account_id(self) -> Optional[str]:
        """The account the BROWSER is signed into, read live (never cached).

        The adapter reads the numeric PokerBet user id when the session
        exposes it, and otherwise the signed-in account's email from the
        bookmaker's own ``LaUserDetails`` cookie (a session that was restored
        from cookies has no localStorage auth blob).  None means unprovable,
        which the guard treats as a refusal, never as a match.

        An EMPTY read is retried (``ACCOUNT_READ_ATTEMPTS`` over roughly
        ``ACCOUNT_READ_SETTLE_S`` each) so a mid-render page is not mistaken
        for a missing session; the settle lets the SPA finish re-rendering,
        and every attempt performs a fresh DOM read.  A read that returns a
        DIFFERENT id is returned immediately: that is a real identity, and
        the guard must be free to refuse it.

        With ``BLM_EXPECTED_ACCOUNT_ID=auto`` the first readable identity is
        pinned as the authorized account; later reads are compared against
        that pin, so signing into a different account blocks the bet.
        """
        attempts = max(1, int(self.ACCOUNT_READ_ATTEMPTS))
        for attempt in range(attempts):
            account = self._read_account_once()
            if account:
                if self._auto_live_account and not getattr(
                        self, "_pinned_live_account", None):
                    self._pinned_live_account = account
                return account
            if attempt + 1 < attempts:
                time.sleep(max(0.0, float(self.ACCOUNT_READ_SETTLE_S)))
        return None

    def _gate(self, command: dict, stake_amount: float) -> dict:
        """Resolve → select → verify the betslip → PRICE/STAKE gate, then STOP.
        Never submits.  Returns {ready, reason, ...}."""
        from blm_v4.execution.browser_bridge import BrowserBridge  # noqa: F401
        try:
            obs = self._bridge.observe(command)
        except ProviderUnavailable:
            raise
        except Exception as e:
            raise ProviderUnavailable(str(e)[:300])
        if obs is None:
            return {"ready": False, "reason": "MARKET_NOT_RESOLVED"}
        try:
            if not self._adapter.click_selection(obs):
                return {"ready": False, "reason": "SELECTION_NOT_ADDED"}
        except Exception as e:
            return {"ready": False, "reason": "CLICK_ERROR", "detail": str(e)[:200]}
        # betslip verify — a click is never proof
        try:
            from blm_v4.execution.betslip_verifier import (
                VERIFIED, verify_leg_in_betslip)
            from blm_v4.execution.selection_model import Selection
            sel = Selection(event=str(command.get("event")
                                       or command.get("game_id") or ""),
                            market=str(command.get("market") or "TOTAL"),
                            position=str(command.get("selection") or "UNDER"),
                            game_id=str(command.get("game_id") or "") or None)
            check = verify_leg_in_betslip(self._adapter, sel, obs.line, obs.price)
            if check.outcome != VERIFIED:
                return {"ready": False, "reason": check.outcome}
        except Exception as e:
            return {"ready": False, "reason": "BETSLIP_UNREADABLE",
                    "detail": str(e)[:200]}
        # the adapter's own final gate (stake read-back, odds bound, control).
        # A SelectionResolver without a final gate still gets the resolve +
        # click + betslip-verify checks above; the real adapter adds its gate.
        prep = getattr(self._adapter, "prepare_submit", None)
        if prep is None:
            return {"ready": True, "reason": "verified", "line": obs.line,
                    "price": obs.price}
        try:
            gate = prep(float(stake_amount), obs)
        except Exception as e:
            return {"ready": False, "reason": "GATE_ERROR", "detail": str(e)[:200]}
        return gate if isinstance(gate, dict) else {"ready": False,
                                                    "reason": "GATE_NO_RESULT"}

    def submit(self, *, execution_id: str, game_id: str, alert_id: str,
               selection: str, price: Optional[float],
               stake_amount: float, market: str = "TOTAL",
               line: Optional[float] = None) -> dict:
        try:
            self._wire()
        except Exception as e:
            # an unreachable browser is DEFINITIVE — no bet exists
            raise ProviderUnavailable(f"browser transport unavailable: {e}")
        try:
            self._register_game(str(game_id))
        except Exception:
            raise ProviderUnavailable("event registration failed")
        command = {"game_id": str(game_id), "alert_id": alert_id,
                   "event": self._event_label(str(game_id)),
                   "market": market, "selection": selection,
                   "line": line, "price": price, "execution_id": execution_id}

        # ── gate-only: prove the chain reaches GATE_READY, never submit ──
        if not self._live:
            gate = self._gate(command, stake_amount)
            if not gate.get("ready"):
                return {"status": "FAILED", "provider_ref": None,
                        "error_code": gate.get("reason") or "GATE_NOT_READY",
                        "error_message": f"gate not ready: {gate.get('reason')}"}
            return {"status": "ACCEPTED",
                    "provider_ref": f"gate-ready-{execution_id}",
                    "error_code": None,
                    "error_message": "GATE_READY — no submit (gate-only mode)"}

        # ── live: the SECOND INTERLOCK is re-checked HERE, at the final
        # submission boundary — after the gate, immediately before the click.
        # Without the explicit server-side opt-in there is NO BET, even if a
        # caller (or a test) invoked this live provider and GATE_READY held.
        if not browser_submit_authorized():
            return {"status": "FAILED", "provider_ref": None,
                    "error_code": "SUBMIT_NOT_AUTHORIZED",
                    "error_message": ("BETTING_BROWSER_SUBMIT is not enabled "
                                      "— real submission refused at the "
                                      "submission boundary")}

        # ── the gate ran inside place_parlay; the outcome is honest ──
        try:
            out = dict(self._bridge.place(command=command,
                                          stake_amount=float(stake_amount)) or {})
        except ProviderUnavailable:
            raise
        except Exception as e:
            # after the placement boundary an exception is AMBIGUOUS
            raise ProviderAmbiguous(str(e)[:300])
        status = out.get("status")
        if status not in ("SUBMITTED", "ACCEPTED", "REJECTED", "FAILED",
                          "UNKNOWN"):
            raise ProviderAmbiguous(f"unmapped bridge status {status!r}")
        return {"status": status, "provider_ref": out.get("provider_ref"),
                "error_code": out.get("error_code"),
                "error_message": out.get("error_message"),
                "odds_accepted": out.get("odds_accepted"),
                "observed_odds": out.get("observed_odds"),
                "observed_line": out.get("observed_line")}


def provider_from_config(cfg) -> BetProvider:
    """The configured provider.  DRY_RUN=true (default) → DryRunProvider;
    DRY_RUN=false → ``PokerBetBrowserProvider`` — the REAL transport that
    drives the proven PokerBet DOM gate (resolve → select with the platform
    strategy → verify the betslip → enter the configured unit size → revalidate
    → GATE_READY → submit).

    Selecting the live provider is NOT the authority to submit: the executor
    re-reads the store's kill switch at the submission boundary, so the UI's
    AUTO-BET switch must be ON for a live submit to reach this provider at all.
    ``live=True`` here means the provider *may* submit once the gate is ready;
    every other guard (account identity, idempotency, exact unit size,
    game/market/direction/line verification) stays mandatory.
    """
    if cfg.dry_run:
        return DryRunProvider()
    return PokerBetBrowserProvider(
        cdp_url=os.environ.get("BETTING_CDP_URL", "http://127.0.0.1:9222"),
        db_path=os.environ.get("BLM_POKERBET_DB") or None,
        place_budget_s=getattr(cfg, "place_budget_s", None),
        live=True)
