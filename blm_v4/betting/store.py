"""Betting persistence — blm_betting.db, a SEPARATE database.

Holds the AUTO BETTING kill-switch state, the execution ledger and the
audit log.  Deliberately NOT part of blm_pokerbet.db: the betting layer
has its own failure domain, and the analytics DBs stay untouched.

SECURITY: no credential value is ever written here.  The only
authentication-related column is ``auth_mode`` (a policy label such as
``env``), never a username, password or token.

UNIQUENESS: ``bet_executions.idempotency_key`` carries a UNIQUE index —
the database itself enforces ONE execution per (game, checkpoint, alert)
opportunity across restarts, retries and concurrent workers.  The
INSERT-OR-IGNORE + check pattern below is the atomic claim.

KILL SWITCH: persisted state defaults OFF.  A missing/corrupt row means
OFF — the absence of an explicit enable is never an enable.  The
frontend-visible switch writes here through the API; the server's own
authority (``BETTING_DRY_RUN``, risk limits) lives above it.
"""
from __future__ import annotations

import hashlib
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any, Optional


class _ClosingConnection(sqlite3.Connection):
    """A connection that is RELEASED when used as a context manager.

    ``with sqlite3.connect(...) as c`` commits (or rolls back) but never
    closes, so every ``with self._conn() as c`` leaked one file descriptor
    per call (observed live 2026-11-26: 852 fds against LimitNOFILE=1024).
    Transaction semantics are unchanged; the connection is now also closed.
    """

    def __exit__(self, exc_type, exc, tb):
        try:
            return super().__exit__(exc_type, exc, tb)
        finally:
            self.close()


SCHEMA = """
CREATE TABLE IF NOT EXISTS betting_config (
    key               TEXT PRIMARY KEY,
    value             TEXT NOT NULL,
    updated_at_utc    TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS betting_game_controls (
    game_id           TEXT PRIMARY KEY,
    enabled           INTEGER NOT NULL CHECK (enabled IN (0,1)),
    updated_at_utc    TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS bet_executions (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    execution_id        TEXT NOT NULL UNIQUE,
    idempotency_key     TEXT NOT NULL UNIQUE,
    game_id             TEXT NOT NULL,
    alert_id            TEXT NOT NULL,
    checkpoint          TEXT NOT NULL,
    market              TEXT NOT NULL DEFAULT 'MONEYLINE_TOTAL_UNDER',
    selection           TEXT NOT NULL DEFAULT 'UNDER',
    triggered_line      REAL,
    price               REAL,
    unit_price          REAL,
    stake_units         REAL,
    stake_amount        REAL,
    status              TEXT NOT NULL,
    execution_state     TEXT,
    elapsed_ms          INTEGER,
    provider_ref        TEXT,
    error_code          TEXT,
    error_message       TEXT,
    requested_at_utc    TEXT NOT NULL,
    submitted_at_utc    TEXT,
    resolved_at_utc     TEXT,
    day_utc             TEXT NOT NULL,
    created_at          TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);

CREATE INDEX IF NOT EXISTS idx_bet_executions_day
    ON bet_executions(day_utc, status);
CREATE INDEX IF NOT EXISTS idx_bet_executions_game
    ON bet_executions(game_id, checkpoint);

CREATE TABLE IF NOT EXISTS bet_audit (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    execution_id      TEXT,
    idempotency_key   TEXT,
    event             TEXT NOT NULL,
    reason            TEXT,
    details           TEXT,   -- JSON, credential-free
    at_utc            TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);

CREATE INDEX IF NOT EXISTS idx_bet_audit_key
    ON bet_audit(idempotency_key);

-- REAL_MONEY_TEST one-shot manual authorizations.  A server-issued,
-- single-use bearer token that authorises ONE manual request while the
-- global AUTO-BET switch is OFF.  It NEVER authorises the autonomous path
-- (that path presents no token).  Only sha256(raw token) is stored; the raw
-- token is printed once by the issuing CLI and never persisted in plaintext.
CREATE TABLE IF NOT EXISTS bet_manual_authorizations (
    token_sha256          TEXT PRIMARY KEY,
    mode                  TEXT NOT NULL,
    stake                 REAL NOT NULL,
    currency              TEXT NOT NULL,
    market                TEXT NOT NULL,
    direction             TEXT NOT NULL,
    game_id               TEXT NOT NULL,
    status                TEXT NOT NULL CHECK (status IN ('ISSUED','CONSUMED')),
    authorized_by         TEXT NOT NULL,
    issued_at_utc         TEXT NOT NULL,
    expires_at_utc        TEXT NOT NULL,
    consumed_at_utc       TEXT,
    consumed_execution_id TEXT
);

CREATE INDEX IF NOT EXISTS idx_bet_manual_auth_live
    ON bet_manual_authorizations(status, expires_at_utc);

-- QUALIFYING-BET LEDGER (operator directive 2026-11-02: "each bet that
-- qualifies should be listed in the UI whether a bet was placed or not").
-- One row per qualifying game moment.  This is a record of the DECISION the
-- fast lane took, never an execution and never an idempotency claim: it can
-- neither authorise nor block a submission.  ``outcome`` is PLACED only when
-- the provider actually accepted/submitted a slip for that row.
CREATE TABLE IF NOT EXISTS bet_candidates (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    dedupe_key        TEXT NOT NULL UNIQUE,
    at_utc            TEXT NOT NULL,
    day_utc           TEXT NOT NULL,
    game_id           TEXT NOT NULL,
    checkpoint        TEXT,
    market            TEXT NOT NULL DEFAULT 'TOTAL',
    selection         TEXT NOT NULL DEFAULT 'UNDER',
    line              REAL,
    price             REAL,
    progress_pct      REAL,
    total_points      REAL,
    required_pace     REAL,
    actual_pace       REAL,
    pace_ratio        REAL,
    shortfall         REAL,
    attempt           INTEGER NOT NULL DEFAULT 0,
    outcome           TEXT NOT NULL,
    reason            TEXT,
    execution_id      TEXT,
    execution_state   TEXT,
    stake_units       REAL,
    stake_amount      REAL,
    updated_at_utc    TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_bet_candidates_day
    ON bet_candidates(day_utc, id DESC);

CREATE TABLE IF NOT EXISTS cohort_perf (
    cohort_code       TEXT NOT NULL,
    basis             TEXT NOT NULL,
    window_start      TEXT NOT NULL,
    window_end        TEXT NOT NULL,
    n                 INTEGER NOT NULL,
    wins              INTEGER NOT NULL,
    wr                REAL,
    wr_lb             REAL,
    roi               REAL,
    bracket           TEXT,
    units             REAL,
    computed_at       TEXT NOT NULL,
    PRIMARY KEY (cohort_code, basis, window_start)
);

CREATE TABLE IF NOT EXISTS bet_class_ledger (
    game_id           TEXT NOT NULL,
    checkpoint        TEXT NOT NULL DEFAULT '',
    cohort_code       TEXT,
    bet_class         TEXT,
    units             REAL,
    price             REAL,
    line              REAL,
    final_total       REAL,
    verdict           TEXT,
    settled_at_utc    TEXT,
    PRIMARY KEY (game_id, checkpoint)
);
"""

# Kill-switch keys (betting_config).  Anything absent/corrupt reads OFF.
KEY_AUTO_ENABLED = "auto_betting_enabled"
KEY_UNIT_PRICE = "unit_price"

_STATUSES = ("PENDING", "WOULD_BET", "SUBMITTING", "SUBMITTED",
             "ACCEPTED", "REJECTED", "BLOCKED", "UNKNOWN",
             "RECONCILING", "EXPIRED", "FAILED", "CANCELLED")
_TERMINAL_STATUSES = {"WOULD_BET", "ACCEPTED", "REJECTED", "BLOCKED",
                      "EXPIRED", "FAILED", "CANCELLED"}


def _now() -> str:
    import datetime as _dt
    return _dt.datetime.now(_dt.timezone.utc).strftime(
        "%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def _day() -> str:
    import datetime as _dt
    return _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%d")


class BettingStore:
    """SQLite-backed config + execution ledger + audit log."""

    def __init__(self, db_path: str):
        self.db_path = str(Path(db_path))
        self._lock = threading.Lock()
        with self._conn() as c:
            c.executescript(SCHEMA)
            self._ensure_execution_columns(c)
            self._ensure_candidate_columns(c)

    @staticmethod
    def _ensure_execution_columns(c: sqlite3.Connection) -> None:
        """Additive migration for execution audit fields; never rebuilds data."""
        existing = {r["name"] for r in c.execute(
            "PRAGMA table_info(bet_executions)").fetchall()}
        additions = {
            "requested_amount": "REAL",
            "accepted_amount": "REAL",
            "simulated_amount": "REAL",
            "unit_limit": "REAL",
            "rejection_reason": "TEXT",
            "execution_state": "TEXT",
            "elapsed_ms": "INTEGER",
        }
        for name, decl in additions.items():
            if name not in existing:
                c.execute(f"ALTER TABLE bet_executions ADD COLUMN {name} {decl}")

    @staticmethod
    def _ensure_candidate_columns(c: sqlite3.Connection) -> None:
        """Additive migration for the bet-class columns; never rebuilds data.

        The bracket columns are nullable on purpose: a row written before this
        change (or by a path that never resolved a cohort) reads as "unclassified",
        and the executor treats an absent class as the pre-existing one-unit
        contract rather than inventing a multiplier.
        """
        existing = {r["name"] for r in c.execute(
            "PRAGMA table_info(bet_candidates)").fetchall()}
        additions = {
            "cohort_code": "TEXT",
            "bet_class": "TEXT",
            "class_units": "REAL",
            "class_basis": "TEXT",
            "class_n": "INTEGER",
            "class_wr": "REAL",
            "class_wr_lb": "REAL",
            "class_floor_wr": "REAL",
            "class_refusal": "TEXT",
            "class_window_start": "TEXT",
            "class_window_end": "TEXT",
            "z_score": "REAL",
            # provenance: which z this row was graded on.  Without it a copied
            # or degenerate value is indistinguishable from a measurement
            # (1,413 rows carried 4.988 and z_source was empty).
            "z_source": "TEXT",
            "z_band": "TEXT",
            "class_hits": "TEXT",
        }
        for name, decl in additions.items():
            if name not in existing:
                c.execute(f"ALTER TABLE bet_candidates ADD COLUMN {name} {decl}")
        c.execute("CREATE INDEX IF NOT EXISTS idx_bet_candidates_class "
                  "ON bet_candidates(bet_class, day_utc)")
        c.execute("CREATE INDEX IF NOT EXISTS idx_bet_candidates_cohort "
                  "ON bet_candidates(cohort_code, at_utc)")

    def _conn(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, timeout=30,
                               factory=_ClosingConnection)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA busy_timeout=30000")
        return conn

    # ── kill switch / config ───────────────────────────────────────────
    def get_config(self, key: str, default: str) -> str:
        try:
            with self._conn() as c:
                row = c.execute(
                    "SELECT value FROM betting_config WHERE key=?",
                    (key,)).fetchone()
            return row["value"] if row else default
        except sqlite3.Error:
            # database unavailable → fail CLOSED (§9): never report enabled
            return default

    def set_config(self, key: str, value: str) -> None:
        with self._lock, self._conn() as c:
            c.execute(
                """INSERT INTO betting_config (key, value, updated_at_utc)
                   VALUES (?, ?, ?)
                   ON CONFLICT(key) DO UPDATE SET value=excluded.value,
                       updated_at_utc=excluded.updated_at_utc""",
                (key, value, _now()))
            c.commit()

    def is_enabled(self) -> bool:
        """The persisted AUTO BETTING switch.  Defaults OFF; corrupt or
        unexpected values read OFF."""
        return self.get_config(KEY_AUTO_ENABLED, "false").strip().lower() \
            == "true"

    def get_unit_price(self) -> Optional[float]:
        try:
            v = float(self.get_config(KEY_UNIT_PRICE, "0"))
        except (TypeError, ValueError):
            return None
        return v if v > 0 else None

    def set_unit_price(self, value: float) -> None:
        self.set_config(KEY_UNIT_PRICE, repr(float(value)))

    def is_game_enabled(self, game_id: str) -> bool:
        """Per-game override; absent rows inherit the global enabled state."""
        with self._conn() as c:
            row = c.execute(
                "SELECT enabled FROM betting_game_controls WHERE game_id=?",
                (str(game_id),)).fetchone()
        return True if row is None else bool(row["enabled"])

    def has_placed_bet(self, game_id: str) -> bool:
        """R4 (operator directive 2026-10-06): True when a REAL bet has already
        been placed for this game.  ONE auto-bet per game — once a bet is
        submitted/accepted for a game, that game is never auto-bet again (at any
        checkpoint)."""
        with self._conn() as c:
            row = c.execute(
                "SELECT 1 FROM bet_executions WHERE game_id=? AND status IN "
                "('SUBMITTED','ACCEPTED') LIMIT 1",
                (str(game_id),)).fetchone()
        return row is not None

    def account_mismatch_today(self) -> int:
        """Claims refused TODAY by the identity guard (``ACCOUNT_MISMATCH``).

        A transient empty identity read blocks a perfectly good bet and burns
        that checkpoint's claim, so this count is an operational fault signal,
        not a betting statistic — the dashboard alarms on it.
        """
        try:
            with self._conn() as c:
                row = c.execute(
                    "SELECT COUNT(*) AS n FROM bet_executions "
                    "WHERE day_utc=? AND status='BLOCKED' "
                    "AND COALESCE(error_code,'')='ACCOUNT_MISMATCH'",
                    (_day(),)).fetchone()
            return int(row["n"]) if row else 0
        except Exception:
            return 0

    def burned_checkpoints_today(self) -> dict:
        """Checkpoints whose claim can NEVER be re-tried, and why.

        ``claim()`` refuses an existing idempotency key forever.  A FAILED row
        whose code is not in the reclaimable sets is therefore a permanent dead
        end for that game+checkpoint: every later pass reports
        ``duplicate_execution`` and the armed candidate can never be placed.
        Measured 2026-11-26: ``armed: 1`` with ``duplicate_execution`` on 118 of
        123 fast-lane passes.  This is the number that makes that visible
        instead of leaving it to be inferred from a refusal list.
        """
        codes = ("ACCOUNT_MISMATCH", "PROVIDER_UNAVAILABLE",
                 *self.RECLAIMABLE_FAILED_CODES)
        ph = ",".join("?" * len(codes))
        where = ("WHERE day_utc=? AND status='FAILED' "
                 f"AND COALESCE(error_code,'') NOT IN ({ph}) "
                 "AND submitted_at_utc IS NULL AND provider_ref IS NULL")
        try:
            with self._conn() as c:
                row = c.execute(
                    "SELECT COUNT(DISTINCT idempotency_key) AS n "
                    f"FROM bet_executions {where}", (_day(), *codes)).fetchone()
                by_code = c.execute(
                    "SELECT COALESCE(error_code,'NONE') AS code, COUNT(*) AS n "
                    f"FROM bet_executions {where} GROUP BY 1 ORDER BY 2 DESC",
                    (_day(), *codes)).fetchall()
            return {"count": int(row["n"]) if row else 0,
                    "by_code": {r["code"]: int(r["n"]) for r in by_code}}
        except Exception:
            return {"count": None, "by_code": {}}

    def attempts_today(self, game_id: str) -> int:
        """How many execution attempts this game already has TODAY.

        Counted from the ledger, not from memory, so the cap survives a
        restart.  Every attempt inserts one row (a retry carries its own
        ``#rN`` idempotency key), so this is the honest count."""
        with self._conn() as c:
            row = c.execute(
                "SELECT COUNT(*) FROM bet_executions WHERE game_id=? "
                "AND day_utc=?", (str(game_id), _day())).fetchone()
        return int(row[0]) if row else 0

    def ambiguous_today(self, game_id: str) -> bool:
        """True when ANY attempt on this game today ended AMBIGUOUS.

        An ambiguous submit may already have moved money; the operator's rule
        is that it is NEVER retried, so the retry path must see it."""
        with self._conn() as c:
            row = c.execute(
                "SELECT 1 FROM bet_executions WHERE game_id=? AND day_utc=? "
                "AND (status='UNKNOWN' OR error_code='PROVIDER_AMBIGUOUS') "
                "LIMIT 1", (str(game_id), _day())).fetchone()
        return row is not None

    def set_game_enabled(self, game_id: str, enabled: bool) -> None:
        with self._lock, self._conn() as c:
            c.execute(
                """INSERT INTO betting_game_controls(game_id, enabled, updated_at_utc)
                   VALUES(?,?,?) ON CONFLICT(game_id) DO UPDATE SET
                   enabled=excluded.enabled, updated_at_utc=excluded.updated_at_utc""",
                (str(game_id), 1 if enabled else 0, _now()))

    def game_controls(self) -> dict[str, bool]:
        with self._conn() as c:
            rows = c.execute(
                "SELECT game_id, enabled FROM betting_game_controls").fetchall()
        return {r["game_id"]: bool(r["enabled"]) for r in rows}

    # ── REAL_MONEY_TEST one-shot manual authorization ──────────────────
    # A server-issued, single-use bearer token that lets ONE manual request
    # execute while the global AUTO-BET switch is OFF.  It NEVER authorises
    # the autonomous path (that path presents no token).  Raw tokens are
    # never stored — only their sha256 — and never enter the ledger.
    _MANUAL_AUTH_MODE = "REAL_MONEY_TEST"

    @staticmethod
    def _token_sha(token: str) -> str:
        import hashlib
        return hashlib.sha256(str(token).encode("utf-8")).hexdigest()

    def issue_manual_authorization(self, *, mode: str, stake: float,
                                   currency: str, market: str, direction: str,
                                   game_id: str, ttl_s: float,
                                   authorized_by: str) -> str:
        """Issue ONE manual REAL_MONEY_TEST token (server-side only).

        Fail-closed: refuses unless the exact test invariants hold (mode
        REAL_MONEY_TEST, exactly R2.00 ZAR, TOTAL/UNDER, a concrete game_id,
        a positive TTL and a named operator).  Returns the RAW token ONCE —
        only its sha256 is persisted.  Issuance is CLI-only; no HTTP route
        exposes it.
        """
        import secrets
        from datetime import datetime, timezone, timedelta
        from blm_v4.betting import stake as _stake

        if mode != _stake.REAL_MONEY_TEST:
            raise ValueError("mode must be REAL_MONEY_TEST")
        if not _stake.is_authorized_test_stake(stake, currency):
            raise ValueError("stake must be exactly R2.00 ZAR")
        if str(market).upper() != "TOTAL" or str(direction).upper() != "UNDER":
            raise ValueError("binding must be TOTAL / UNDER")
        gid = str(game_id or "").strip()
        if not gid:
            raise ValueError("game_id binding is required")
        actor = str(authorized_by or "").strip()
        if not actor:
            raise ValueError("authorized_by (operator) is required")
        ttl = float(ttl_s)
        if not (ttl > 0):
            raise ValueError("ttl_s must be positive")

        token = secrets.token_urlsafe(32)
        now = datetime.now(timezone.utc)
        expires = (now + timedelta(seconds=ttl)).strftime(
            "%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"
        with self._lock, self._conn() as c:
            c.execute(
                """INSERT INTO bet_manual_authorizations
                   (token_sha256, mode, stake, currency, market, direction,
                    game_id, status, authorized_by, issued_at_utc,
                    expires_at_utc, consumed_at_utc, consumed_execution_id)
                   VALUES (?,?,?,?,?,?,?, 'ISSUED', ?, ?, ?, NULL, NULL)""",
                (self._token_sha(token), _stake.REAL_MONEY_TEST, float(stake),
                 str(currency).upper(), "TOTAL", "UNDER", gid, actor,
                 _now(), expires))
            c.commit()
        return token

    def consume_manual_authorization(self, token, *, execution_id: str,
                                     game_id: str, market: str, direction: str,
                                     stake: float, currency: str) -> bool:
        """Atomically consume ONE manual token for a request that matches its
        binding exactly.

        Returns True ONLY on a fresh, unexpired, exact match — and marks the
        row CONSUMED inside the same transaction (single-use, replay-proof).
        Anything else (unknown / expired / already used / any binding
        mismatch) returns False WITHOUT consuming, so a mistake never burns
        the token.  Fail-closed on any store error.
        """
        from datetime import datetime, timezone
        from blm_v4.betting import stake as _stake

        if not isinstance(token, str) or not token.strip():
            return False
        if not _stake.is_authorized_test_stake(stake, currency):
            return False
        if str(market).upper() != "TOTAL" or str(direction).upper() != "UNDER":
            return False
        gid = str(game_id or "").strip()
        try:
            token_sha = self._token_sha(token)
            with self._lock, self._conn() as c:
                c.execute("BEGIN IMMEDIATE")
                row = c.execute(
                    "SELECT * FROM bet_manual_authorizations "
                    "WHERE token_sha256=?", (token_sha,)).fetchone()
                if row is None or row["status"] != "ISSUED":
                    c.commit()
                    return False
                try:
                    exp_t = datetime.strptime(
                        row["expires_at_utc"], "%Y-%m-%dT%H:%M:%S.%fZ"
                    ).replace(tzinfo=timezone.utc)
                except (ValueError, TypeError):
                    c.commit()
                    return False
                if datetime.now(timezone.utc) >= exp_t:
                    c.commit()
                    return False
                if (row["mode"] != self._MANUAL_AUTH_MODE
                        or row["game_id"] != gid
                        or abs(float(row["stake"]) - 2.00) > 1e-9
                        or str(row["currency"]).upper() != "ZAR"
                        or str(row["market"]).upper() != "TOTAL"
                        or str(row["direction"]).upper() != "UNDER"):
                    c.commit()
                    return False
                cur = c.execute(
                    """UPDATE bet_manual_authorizations
                       SET status='CONSUMED', consumed_at_utc=?,
                           consumed_execution_id=?
                       WHERE token_sha256=? AND status='ISSUED'""",
                    (_now(), str(execution_id), token_sha))
                c.commit()
                return cur.rowcount == 1
        except sqlite3.Error:
            return False

    def manual_authorization_is_consumed(self, token, execution_id: str) -> bool:
        """True only when the token row is CONSUMED and bound to this
        ``execution_id`` (the executor's defence-in-depth re-check at the
        submission boundary).  Fail-closed on any store error."""
        if not isinstance(token, str) or not token.strip():
            return False
        try:
            with self._conn() as c:
                row = c.execute(
                    "SELECT status, consumed_execution_id FROM "
                    "bet_manual_authorizations WHERE token_sha256=?",
                    (self._token_sha(token),)).fetchone()
            return bool(row and row["status"] == "CONSUMED"
                        and row["consumed_execution_id"] == str(execution_id))
        except sqlite3.Error:
            return False

    # ── idempotent claim ───────────────────────────────────────────────
    #: BLOCK reasons that are TRANSIENT and provably money-free: the claim was
    #: refused before any submission, so a later pass may safely try again.  A
    #: kill switch, a daily cap, an exposure cap or an ambiguity hold is NOT
    #: here on purpose — those are operator or money decisions, not faults.
    RECLAIMABLE_BLOCK_CODES = ("ACCOUNT_MISMATCH", "PROVIDER_UNAVAILABLE")
    #: FAILED rows that are still provably PRE-SUBMISSION and may therefore be
    #: re-claimed.  ``dom.submit`` returns at the submit CONTROL gate BEFORE the
    #: BET NOW click — no ticket exists, ``submitted_at_utc`` is never stamped
    #: and no provider ref is ever issued — so the bookmaker holds no position.
    #: Without this the armed checkpoint was burned for the rest of the day:
    #: measured 2026-11-25/26, 201 such failures in the ledger and every later
    #: pass on the same checkpoint refused with ``duplicate_execution``, then
    #: ``alert_stale`` once the observation aged out (live: 118 of 123 passes in
    #: a 20-minute window).  Only these codes — a FAILED row with any other code
    #: (STAKE_MISMATCH, SUBMIT_FAILED, GAME_ID_MISMATCH) may have reached the
    #: bookmaker and stays un-reclaimable.
    #:
    #: ``REVALIDATION_*`` refusals are produced by ``revalidate.revalidate`` at
    #: the submission boundary, i.e. BEFORE ``provider.submit`` is ever called,
    #: so they are pre-submission for the same reason.  Only the pace refusal is
    #: listed here: the other revalidation codes (stale capture, unreadable
    #: capture, price drift, market heat) mean the opportunity itself is gone,
    #: so re-trying them buys nothing and would only churn claims.
    RECLAIMABLE_FAILED_CODES = (
        "SUBMIT_CONTROL_UNAVAILABLE",
        "REVALIDATION_PACE_BELOW_EXECUTION_THRESHOLD",
    )
    #: How many times ONE checkpoint may be re-claimed after transient blocks.
    MAX_RECLAIMS = 2

    def _insert_claim(self, c, rec: dict, ik: str) -> int:
        """INSERT OR IGNORE one claim row; returns the affected row count."""
        return c.execute(
            """INSERT OR IGNORE INTO bet_executions
               (execution_id, idempotency_key, game_id, alert_id,
                checkpoint, market, selection, triggered_line, price,
                unit_price, stake_units, stake_amount, status,
                execution_state,
                requested_at_utc, day_utc, requested_amount,
                accepted_amount, simulated_amount, unit_limit,
                rejection_reason)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (rec["execution_id"], ik, rec["game_id"], rec["alert_id"],
             rec["checkpoint"], rec.get("market") or
             "MONEYLINE_TOTAL_UNDER", rec.get("selection") or "UNDER",
             rec.get("triggered_line"), rec.get("price"),
             rec.get("unit_price"), rec.get("stake_units"),
             rec.get("stake_amount"), rec.get("status") or "PENDING",
             rec.get("execution_state") or rec.get("status") or "PENDING",
             _now(), _day(), rec.get("requested_amount"),
             rec.get("accepted_amount"), rec.get("simulated_amount"),
             rec.get("unit_limit"), rec.get("rejection_reason"))).rowcount

    def _reclaimable(self, row) -> bool:
        """True when an existing claim can be re-attempted without money risk."""
        if row is None:
            return False
        status = (row["status"] or "").upper()
        code = row["error_code"] or ""
        if status == "BLOCKED":
            if code not in self.RECLAIMABLE_BLOCK_CODES:
                return False
        elif status == "FAILED":
            if code not in self.RECLAIMABLE_FAILED_CODES:
                return False
        else:
            return False
        # provably pre-submission: nothing was sent and no receipt exists
        return not row["submitted_at_utc"] and not row["provider_ref"]

    def claim(self, rec: dict) -> tuple[bool, Optional[dict]]:
        """Atomically claim an execution slot for ``rec``'s idempotency
        key.

        Returns ``(claimed, existing)``.  When the key already exists the
        claim is refused and the EXISTING record is returned — the caller
        must not bet again.  The INSERT OR IGNORE + SELECT pair runs
        inside one transaction so two concurrent workers can never both
        win (§4 / concurrency test).

        EXCEPTION — a TRANSIENTLY BLOCKED claim, and a FAILED claim whose
        failure is provably pre-submission (the submit-control gate refuses
        before the click), is re-claimable.  Such a claim is money-free and
        used to burn that checkpoint for the rest of the day: the armed
        candidate then failed with ``duplicate_execution`` forever.  Such a row
        is re-claimed under its own ``<key>#rc<N>`` identity, bounded by
        :data:`MAX_RECLAIMS`, so nothing is overwritten: the blocked row keeps
        its status, error and audit trail, and the new attempt is a new row.
        """
        ik = rec["idempotency_key"]
        with self._lock, self._conn() as c:
            c.execute("BEGIN IMMEDIATE")
            if self._insert_claim(c, rec, ik) == 0:
                row = c.execute(
                    "SELECT * FROM bet_executions WHERE idempotency_key=?",
                    (ik,)).fetchone()
                if self._reclaimable(row):
                    used = c.execute(
                        "SELECT COUNT(*) AS n FROM bet_executions "
                        "WHERE idempotency_key LIKE ?", (f"{ik}#rc%",)
                    ).fetchone()["n"]
                    if used < self.MAX_RECLAIMS:
                        new_ik = f"{ik}#rc{used + 1}"
                        retry = dict(rec)
                        retry["idempotency_key"] = new_ik
                        retry["execution_id"] = "bet-" + hashlib.sha256(
                            new_ik.encode("utf-8")).hexdigest()[:20]
                        if self._insert_claim(c, retry, new_ik):
                            new_row = c.execute(
                                "SELECT * FROM bet_executions "
                                "WHERE idempotency_key=?", (new_ik,)).fetchone()
                            c.commit()
                            return True, (dict(new_row) if new_row else None)
                c.commit()
                return False, (dict(row) if row else None)
            row = c.execute(
                "SELECT * FROM bet_executions WHERE idempotency_key=?",
                (ik,)).fetchone()
            c.commit()
            return True, (dict(row) if row else None)

    def update_status(self, execution_id: str, status: str,
                      provider_ref: Optional[str] = None,
                      error_code: Optional[str] = None,
                      error_message: Optional[str] = None,
                      accepted_amount: Optional[float] = None,
                      simulated_amount: Optional[float] = None,
                      rejection_reason: Optional[str] = None,
                      execution_state: Optional[str] = None,
                      price: Optional[float] = None) -> None:
        """Advance a record's state machine (§5 vocabulary only)."""
        assert status in _STATUSES, status
        with self._lock, self._conn() as c:
            current_time = _now()
            resolved_at = current_time if status in _TERMINAL_STATUSES else None
            sets = ["status=?", "execution_state=?", "resolved_at_utc=?",
                    "elapsed_ms=MAX(0, CAST((julianday(?) - "
                    "julianday(requested_at_utc))*86400000 AS INTEGER))"]
            args: list = [status, execution_state or status,
                          resolved_at, current_time]
            if status in ("SUBMITTING", "SUBMITTED"):
                sets.append("submitted_at_utc=?")
                args.append(_now())
            if provider_ref is not None:
                sets.append("provider_ref=?")
                args.append(provider_ref)
            if error_code is not None:
                sets.append("error_code=?")
                args.append(error_code)
            if error_message is not None:
                sets.append("error_message=?")
                args.append(str(error_message)[:500])
            if accepted_amount is not None:
                sets.append("accepted_amount=?")
                args.append(float(accepted_amount))
            if price is not None:
                sets.append("price=?")
                args.append(float(price))
            if simulated_amount is not None:
                sets.append("simulated_amount=?")
                args.append(float(simulated_amount))
            if rejection_reason is not None:
                sets.append("rejection_reason=?")
                args.append(str(rejection_reason)[:300])
            args.append(execution_id)
            c.execute(f"UPDATE bet_executions SET {', '.join(sets)} "
                      "WHERE execution_id=?", args)
            c.commit()

    # ── qualifying-bet ledger (decisions, not submissions) ─────────────
    def record_candidate(self, rec: dict) -> Optional[int]:
        """Upsert ONE qualifying-bet row and return its id.

        Keyed by ``dedupe_key`` (game + progress band + attempt), so the
        lane's 3-second passes refresh one row instead of filling the table.
        Every field is overwritten on refresh — the row is the LATEST
        decision for that moment, which is what the UI needs.  Fail-soft:
        a broken record never stops the lane.
        """
        key = rec.get("dedupe_key")
        if not key:
            return None
        now = _now()
        try:
            with self._lock, self._conn() as c:
                c.execute(
                    """INSERT INTO bet_candidates
                       (dedupe_key, at_utc, day_utc, game_id, checkpoint,
                        market, selection, line, price, progress_pct,
                        total_points, required_pace, actual_pace, pace_ratio,
                        shortfall, attempt, outcome, reason, execution_id,
                        execution_state, stake_units, stake_amount,
                        cohort_code, bet_class, class_units, class_basis,
                        class_n, class_wr, class_wr_lb, class_floor_wr,
                        class_refusal, class_window_start, class_window_end,
                        z_score, z_source, z_band, class_hits,
                        updated_at_utc)
                       VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                       ON CONFLICT(dedupe_key) DO UPDATE SET
                        at_utc=CASE WHEN bet_candidates.outcome='PLACED'
                                     THEN bet_candidates.at_utc
                                     ELSE excluded.at_utc END,
                        checkpoint=CASE WHEN bet_candidates.outcome='PLACED'
                                        THEN bet_candidates.checkpoint
                                        ELSE excluded.checkpoint END,
                        line=CASE WHEN bet_candidates.outcome='PLACED'
                                  THEN bet_candidates.line ELSE excluded.line END,
                        price=CASE WHEN bet_candidates.outcome='PLACED'
                                   THEN bet_candidates.price ELSE excluded.price END,
                        progress_pct=CASE WHEN bet_candidates.outcome='PLACED'
                                          THEN bet_candidates.progress_pct
                                          ELSE excluded.progress_pct END,
                        total_points=CASE WHEN bet_candidates.outcome='PLACED'
                                          THEN bet_candidates.total_points
                                          ELSE excluded.total_points END,
                        required_pace=CASE WHEN bet_candidates.outcome='PLACED'
                                           THEN bet_candidates.required_pace
                                           ELSE excluded.required_pace END,
                        actual_pace=CASE WHEN bet_candidates.outcome='PLACED'
                                         THEN bet_candidates.actual_pace
                                         ELSE excluded.actual_pace END,
                        pace_ratio=CASE WHEN bet_candidates.outcome='PLACED'
                                        THEN bet_candidates.pace_ratio
                                        ELSE excluded.pace_ratio END,
                        shortfall=CASE WHEN bet_candidates.outcome='PLACED'
                                       THEN bet_candidates.shortfall
                                       ELSE excluded.shortfall END,
                        outcome=CASE WHEN bet_candidates.outcome='PLACED'
                                     THEN 'PLACED' ELSE excluded.outcome END,
                        reason=CASE WHEN bet_candidates.outcome='PLACED'
                                    THEN bet_candidates.reason
                                    ELSE excluded.reason END,
                        execution_id=CASE WHEN bet_candidates.outcome='PLACED'
                                          THEN bet_candidates.execution_id
                                          ELSE COALESCE(excluded.execution_id,
                                               bet_candidates.execution_id) END,
                        execution_state=CASE WHEN bet_candidates.outcome='PLACED'
                                             THEN bet_candidates.execution_state
                                             ELSE COALESCE(excluded.execution_state,
                                                  bet_candidates.execution_state) END,
                        stake_units=CASE WHEN bet_candidates.outcome='PLACED'
                                         THEN bet_candidates.stake_units
                                         ELSE COALESCE(excluded.stake_units,
                                              bet_candidates.stake_units) END,
                        stake_amount=CASE WHEN bet_candidates.outcome='PLACED'
                                          THEN bet_candidates.stake_amount
                                          ELSE COALESCE(excluded.stake_amount,
                                               bet_candidates.stake_amount) END,
                        cohort_code=COALESCE(excluded.cohort_code,
                                             bet_candidates.cohort_code),
                        bet_class=COALESCE(excluded.bet_class,
                                           bet_candidates.bet_class),
                        class_units=COALESCE(excluded.class_units,
                                             bet_candidates.class_units),
                        class_basis=COALESCE(excluded.class_basis,
                                             bet_candidates.class_basis),
                        class_n=COALESCE(excluded.class_n,
                                         bet_candidates.class_n),
                        class_wr=COALESCE(excluded.class_wr,
                                          bet_candidates.class_wr),
                        class_wr_lb=COALESCE(excluded.class_wr_lb,
                                             bet_candidates.class_wr_lb),
                        class_floor_wr=COALESCE(excluded.class_floor_wr,
                                                bet_candidates.class_floor_wr),
                        class_refusal=COALESCE(excluded.class_refusal,
                                               bet_candidates.class_refusal),
                        class_window_start=COALESCE(excluded.class_window_start,
                                                    bet_candidates.class_window_start),
                        class_window_end=COALESCE(excluded.class_window_end,
                                                  bet_candidates.class_window_end),
                        z_score=COALESCE(excluded.z_score, bet_candidates.z_score),
                        z_source=COALESCE(excluded.z_source,
                                          bet_candidates.z_source),
                        z_band=COALESCE(excluded.z_band, bet_candidates.z_band),
                        class_hits=COALESCE(excluded.class_hits,
                                            bet_candidates.class_hits),
                        updated_at_utc=excluded.updated_at_utc""",
                    (key, rec.get("at_utc") or now, rec.get("day_utc") or _day(),
                     str(rec.get("game_id")), rec.get("checkpoint"),
                     rec.get("market") or "TOTAL",
                     rec.get("selection") or "UNDER", rec.get("line"),
                     rec.get("price"), rec.get("progress_pct"),
                     rec.get("total_points"), rec.get("required_pace"),
                     rec.get("actual_pace"), rec.get("pace_ratio"),
                     rec.get("shortfall"), int(rec.get("attempt") or 0),
                     rec.get("outcome") or "NOT_PLACED", rec.get("reason"),
                     rec.get("execution_id"), rec.get("execution_state"),
                     rec.get("stake_units"), rec.get("stake_amount"),
                     rec.get("cohort_code"), rec.get("bet_class"),
                     rec.get("class_units"), rec.get("class_basis"),
                     rec.get("class_n"), rec.get("class_wr"),
                     rec.get("class_wr_lb"), rec.get("class_floor_wr"),
                     rec.get("class_refusal"), rec.get("class_window_start"),
                     rec.get("class_window_end"),
                     rec.get("z_score"), rec.get("z_source"),
                     rec.get("z_band"),
                     rec.get("class_hits"), now))
                row = c.execute(
                    "SELECT id FROM bet_candidates WHERE dedupe_key=?",
                    (key,)).fetchone()
            return row["id"] if row else None
        except sqlite3.Error:
            return None

    def candidates_recent(self, *, limit: int = 50, day: str = "") -> list[dict]:
        """Newest qualifying-bet rows first (optionally one day only)."""
        where, args = ("WHERE day_utc=?", [day]) if day else ("", [])
        try:
            with self._conn() as c:
                rows = c.execute(
                    f"SELECT * FROM bet_candidates {where} "
                    "ORDER BY id DESC LIMIT ?",
                    (*args, max(1, min(int(limit), 500)))).fetchall()
            return [dict(r) for r in rows]
        except sqlite3.Error:
            return []

    def candidate_game_ids(self) -> list[str]:
        """Every distinct game id that ever cleared the gate."""
        try:
            with self._conn() as c:
                rows = c.execute(
                    "SELECT DISTINCT game_id FROM bet_candidates").fetchall()
            return [str(r["game_id"]) for r in rows if r["game_id"]]
        except sqlite3.Error:
            return []

    def candidates_latest_per_game(self, *, limit: int = 2000, day: str = "") -> list[dict]:
        """The newest decision row for EVERY game that ever cleared the gate.

        ``candidates_recent`` is windowed by row count, so a busy day can push
        older fixtures out of the panel entirely.  The operator directive
        (2026-11-02) requires a gate-qualified game to stay listed whether a
        slip was placed or not, so this returns one row per ``game_id`` across
        the whole ledger (optionally one day), newest first.
        """
        where, args = ("WHERE day_utc=?", [day]) if day else ("", [])
        try:
            with self._conn() as c:
                rows = c.execute(
                    "SELECT * FROM bet_candidates "
                    "WHERE id IN (SELECT MAX(id) FROM bet_candidates "
                    f"             {where} GROUP BY game_id) "
                    "ORDER BY id DESC LIMIT ?",
                    (*args, max(1, min(int(limit), 5000)))).fetchall()
            return [dict(r) for r in rows]
        except sqlite3.Error:
            return []

    def placed_executions_for(self, game_ids) -> dict:
        """game_id -> the NEWEST placed execution for it.

        The execution ledger is the authority on whether a bet exists — a
        placement made by any executor (poll worker, fast lane, manual) lands
        in ``bet_executions``, and only some of those paths also write a
        ``bet_candidates`` row.  The qualifying-bets panel therefore reads
        placement from HERE and never infers it from a decision row.
        READ-ONLY; unknown / unplaced ids are simply absent from the map.
        """
        ids = [str(g) for g in dict.fromkeys(game_ids or []) if str(g)]
        if not ids:
            return {}
        out: dict = {}
        try:
            with self._conn() as c:
                for i in range(0, len(ids), 400):
                    chunk = ids[i:i + 400]
                    rows = c.execute(
                        "SELECT execution_id, game_id, status, triggered_line, "
                        "       price, stake_amount, requested_at_utc, "
                        "       submitted_at_utc, day_utc "
                        "  FROM bet_executions "
                        " WHERE status IN ('SUBMITTED','ACCEPTED','SETTLED','PUSHED') "
                        f"   AND game_id IN ({','.join('?' * len(chunk))}) "
                        " ORDER BY id", chunk).fetchall()
                    for r in rows:      # last row per game = newest
                        out[str(r["game_id"])] = {
                            "execution_id": r["execution_id"],
                            # same value as the map key: additive, so a panel
                            # that flattens the map still knows the fixture
                            "game_id": str(r["game_id"]),
                            "status": r["status"],
                            "line": r["triggered_line"],
                            "price": r["price"],
                            "stake_amount": r["stake_amount"],
                            "at_utc": r["submitted_at_utc"] or r["requested_at_utc"],
                            "day_utc": r["day_utc"],
                        }
        except sqlite3.Error:
            return {}
        return out

    def get_execution(self, execution_id: str) -> Optional[dict]:
        with self._conn() as c:
            row = c.execute(
                "SELECT * FROM bet_executions WHERE execution_id=?",
                (execution_id,)).fetchone()
        return dict(row) if row else None

    def get_by_idempotency(self, key: str) -> Optional[dict]:
        with self._conn() as c:
            row = c.execute(
                "SELECT * FROM bet_executions WHERE idempotency_key=?",
                (key,)).fetchone()
        return dict(row) if row else None

    def latest_for_game(self, game_id: str) -> Optional[dict]:
        with self._conn() as c:
            row = c.execute(
                "SELECT * FROM bet_executions WHERE game_id=? "
                "ORDER BY id DESC LIMIT 1", (str(game_id),)).fetchone()
        return dict(row) if row else None

    def history(self, *, query: str = "", status: str = "",
                game_id: str = "", limit: int = 100) -> list[dict]:
        clauses, args = [], []
        if status:
            clauses.append("status=?")
            args.append(status.upper())
        if game_id:
            clauses.append("game_id=?")
            args.append(game_id)
        if query:
            clauses.append("(game_id LIKE ? OR alert_id LIKE ? OR "
                           "execution_id LIKE ? OR provider_ref LIKE ? OR "
                           "error_code LIKE ? OR error_message LIKE ?)")
            args.extend([f"%{query}%"] * 6)
        where = ("WHERE " + " AND ".join(clauses)) if clauses else ""
        with self._conn() as c:
            rows = c.execute(
                f"SELECT * FROM bet_executions {where} ORDER BY id DESC LIMIT ?",
                (*args, max(1, min(int(limit), 500)))).fetchall()
        return [dict(r) for r in rows]

    def audit_recent(self, *, execution_id: str = "",
                     limit: int = 100) -> list[dict]:
        where = "WHERE execution_id=?" if execution_id else ""
        args = (execution_id, max(1, min(int(limit), 500))) if execution_id else (
            max(1, min(int(limit), 500)),)
        with self._conn() as c:
            rows = c.execute(
                f"SELECT * FROM bet_audit {where} ORDER BY id DESC LIMIT ?",
                args).fetchall()
        return [dict(r) for r in rows]

    def explorer_tables(self) -> dict[str, list[str]]:
        allowed = {
            "bet_executions": ["id", "execution_id", "idempotency_key",
                "game_id", "alert_id", "checkpoint", "market", "selection",
                "triggered_line", "price", "unit_price", "stake_units",
                "stake_amount", "requested_amount", "accepted_amount",
                "simulated_amount", "unit_limit", "status", "execution_state",
                "provider_ref", "error_code", "error_message", "rejection_reason",
                "requested_at_utc", "submitted_at_utc", "resolved_at_utc",
                "elapsed_ms", "day_utc"],
            "bet_audit": ["id", "execution_id", "idempotency_key", "event",
                "reason", "details", "at_utc"],
            "betting_config": ["key", "value", "updated_at_utc"],
            "betting_game_controls": ["game_id", "enabled", "updated_at_utc"],
        }
        return allowed

    def explore(self, table: str, *, query: str = "", page: int = 1,
                page_size: int = 50) -> dict:
        columns_by_table = self.explorer_tables()
        if table not in columns_by_table:
            raise ValueError("table is not available in the betting explorer")
        columns = columns_by_table[table]
        page = max(1, int(page))
        page_size = max(1, min(int(page_size), 200))
        # Config inspection is restricted to non-secret operational keys.
        where, args = ("WHERE key IN (?,?)", [KEY_AUTO_ENABLED, KEY_UNIT_PRICE]) \
            if table == "betting_config" else ("", [])
        if query:
            searchable = [c for c in columns if c not in ("details",)]
            search = " OR ".join(f"CAST({c} AS TEXT) LIKE ?" for c in searchable)
            where = (where + " AND " if where else "WHERE ") + f"({search})"
            args.extend([f"%{query}%"] * len(searchable))
        projection = ",".join(columns)
        with self._conn() as c:
            total = c.execute(
                f"SELECT COUNT(*) FROM {table} {where}", args).fetchone()[0]
            rows = c.execute(
                f"SELECT {projection} FROM {table} {where} "
                f"ORDER BY 1 DESC LIMIT ? OFFSET ?",
                (*args, page_size, (page - 1) * page_size)).fetchall()
        return {"table": table, "columns": columns,
                "rows": [dict(r) for r in rows], "page": page,
                "page_size": page_size, "total": int(total)}

    def recent(self, limit: int = 50) -> list[dict]:
        with self._conn() as c:
            rows = c.execute(
                "SELECT * FROM bet_executions ORDER BY id DESC LIMIT ?",
                (int(limit),)).fetchall()
        return [dict(r) for r in rows]

    # ── daily aggregates for the risk limits ──────────────────────────
    def today_stats(self) -> dict:
        """Today's ACCEPTED (+SUBMITTED/UNKNOWN — money may be in play)
        execution counts and exposure, in the UTC day the records carry.

        SUBMITTED and UNKNOWN count toward exposure: a submission whose
        outcome is unresolved might still be live money — the risk limit
        must assume the worst (§9)."""
        day = _day()
        counted = ("WOULD_BET", "SUBMITTING", "SUBMITTED", "ACCEPTED",
                   "UNKNOWN", "RECONCILING")
        try:
            with self._conn() as c:
                n = c.execute(
                    f"""SELECT COUNT(*) AS n FROM bet_executions
                        WHERE day_utc=? AND status IN
                        ({','.join('?' * len(counted))})""",
                    (day, *counted)).fetchone()["n"]
                amt = c.execute(
                    f"""SELECT COALESCE(SUM(stake_amount),0) AS amt
                        FROM bet_executions
                        WHERE day_utc=? AND status IN
                        ({','.join('?' * len(counted))})""",
                    (day, *counted)).fetchone()["amt"]
        except sqlite3.Error:
            # database unavailable → the limits cannot be verified → the
            # executor must refuse to bet (§9).  Report as exhausted.
            return {"day": day, "bets": None, "amount": None,
                    "verifiable": False}
        return {"day": day, "bets": int(n), "amount": float(amt or 0.0),
                "verifiable": True}

    # ── restart hygiene: orphan reap ───────────────────────────────────
    #: states a live process can be in — anything here that PREDATES this
    #: process belongs to a process that is gone.
    NONTERMINAL = ("SUBMITTING", "PENDING", "RECONCILING")

    def reap_orphans(self, *, started_at_utc: str,
                     error_code: str = "ORPHANED_BY_RESTART") -> list[dict]:
        """Flip non-terminal rows left by a PREVIOUS process to UNKNOWN.

        The claim row is written before the provider call, so a process that
        dies between claim and result leaves SUBMITTING/PENDING/RECONCILING
        forever.  Measured 2026-11-02: a systemd restart SIGKILLed the server
        10 s after a claim (TimeoutStopSec 15 < a 25 s shutdown join) and left
        execution 3681 stuck in SUBMITTING with no result row — the account
        showed no bet and an unchanged balance, so it was never in flight.

        Only rows created before ``started_at_utc`` are touched; one
        transaction; one ``bet_audit`` result row per execution so the
        provenance survives.  Returns the rows it changed.
        """
        out: list[dict] = []
        marks = ",".join("?" * len(self.NONTERMINAL))
        with self._lock, self._conn() as c:
            rows = c.execute(
                f"""SELECT id, execution_id, idempotency_key, game_id,
                           status, stake_amount, created_at
                      FROM bet_executions
                     WHERE status IN ({marks}) AND created_at < ?""",
                (*self.NONTERMINAL, started_at_utc)).fetchall()
            if not rows:
                return []
            now = _now()
            for r in rows:
                c.execute(
                    """UPDATE bet_executions
                          SET status='UNKNOWN', execution_state='UNKNOWN',
                              error_code=?, error_message=?,
                              resolved_at_utc=?
                        WHERE id=? AND status=?""",
                    (error_code,
                     "process ended before a result was recorded; no fill "
                     "proven — check the bookmaker history for this stake",
                     now, r["id"], r["status"]))
                c.execute(
                    """INSERT INTO bet_audit
                       (execution_id, idempotency_key, event, reason, details)
                       VALUES (?,?,?,?,?)""",
                    (r["execution_id"], r["idempotency_key"], "result",
                     "reaped: non-terminal row from a previous process",
                     _safe_json({"result": "UNKNOWN",
                                 "guard": "orphan_reap",
                                 "previous_status": r["status"],
                                 "error_code": error_code})))
                out.append(dict(r))
            c.commit()
        return out

    # ── bet classes (operator directive 2026-11-26) ────────────────────
    def class_perf_latest(self, cohort: str, basis: str = "marginal") -> dict | None:
        """The newest measured rollup for one cohort, or None when absent."""
        try:
            with self._conn() as c:
                row = c.execute(
                    """SELECT * FROM cohort_perf
                        WHERE cohort_code=? AND basis=?
                        ORDER BY computed_at DESC LIMIT 1""",
                    (cohort, basis)).fetchone()
            return dict(row) if row else None
        except sqlite3.Error:
            return None

    def set_class_config(self, cfg: dict) -> None:
        """Persist the operator-editable bracket thresholds (betting_config keys)."""
        for key, value in cfg.items():
            if key.startswith("bet_class_"):
                self.set_config(key, str(value))

    # ── audit (credential-free by construction) ────────────────────────
    def audit(self, event: str, idempotency_key: Optional[str] = None,
              execution_id: Optional[str] = None,
              reason: Optional[str] = None,
              details: Optional[dict] = None) -> None:
        try:
            with self._lock, self._conn() as c:
                c.execute(
                    """INSERT INTO bet_audit
                       (execution_id, idempotency_key, event, reason,
                        details) VALUES (?,?,?,?,?)""",
                    (execution_id, idempotency_key, event, reason,
                     _safe_json(details)))
        except sqlite3.Error:
            pass  # audit best-effort; never breaks the decision path


def _safe_json(d: Optional[dict]) -> Optional[str]:
    import json
    if not d:
        return None
    try:
        return json.dumps(d, default=str, sort_keys=True)
    except (TypeError, ValueError):
        return None
