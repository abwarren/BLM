"""LIVE z — the descriptive fair-vs-market deviation, computed at decision time.

Why this exists: the stored ``deviation_residuals.z_score`` is written by a batch
that runs a MEDIAN 114 MINUTES behind the observation (p10 34 min), so a fresh lane
row never has one.  Everything the statistic needs is available live, though:

    residual = live_total_line - projected_final_total     (both on the observation)
    bucket   = classification | period                    (period from progress)
    z        = (residual - cold mean) / cold sample std    (prior residuals only)

This module is a SHADOW signal (operator directive 2026-11-26): it fills the ledger's
``z_score`` so the >= 2 rule can be measured forward, and it is NOT wired into any
gate or stake until that measurement clears the bracket's own floor.

Fails CLOSED-to-None: an unprovable input returns None rather than a number, so a
missing benchmark can never manufacture a signal.
"""
from __future__ import annotations

import json
import math
import os
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any, Optional

#: std at/below this is undefined (same constant as ``deviation.Z_EPS``)
Z_EPS = 1e-9

#: one aggregate per bucket per minute — a bucket holds ~1M residuals, so this is
#: the only affordable cadence (measured ~50-150 ms per scan).
CACHE_TTL_S = 60.0

#: (db_path, benchmark_key) -> (fetched_at_monotonic, n, mean, std)
_CACHE: dict[tuple[str, str], tuple[float, int, Optional[float], Optional[float]]] = {}

#: Fair-model cold bucket.  Stats are over line - fair_total from
#: clean_projections (the same quantity the live z now standardises), cached
#: in memory and persisted to a JSON sidecar so a restart does not re-scan
#: ~2M rows per bucket.  TTL is long: the fair residual distribution moves
#: slowly and the scan costs ~5 s per bucket.
FAIR_CACHE_TTL_S = 21600.0
_FAIR_MEM: dict[tuple[str, str], tuple[float, int, Optional[float], Optional[float]]] = {}
_FAIR_FILE_MEM: dict[str, dict] = {}
_FAIR_LOCK = threading.Lock()
_FAIR_Q_LABEL = {1: "1st Quarter", 2: "2nd Quarter", 3: "3rd Quarter", 4: "4th Quarter"}

#: ── degeneracy guard (2026-12-01) ──────────────────────────────────────
#: A bucket-standardised z is a continuous quantity, so the SAME exact value
#: cannot legitimately serve many different games.  It did: 1,413 of 1,573
#: `bet_candidates` rows carried z = 4.988 -- one game's 2026-11-02 snapshot --
#: with no `z_source`, and 4.988 cleared every floor in the system (Z1+/Z2+/
#: Z2+TC-X).  A repeated value is therefore treated as NO VALUE: the caller
#: gets None and records the reason, never a number it cannot attribute.
Z_REPEAT_LIMIT = int(os.environ.get("BLM_Z_REPEAT_LIMIT", "3"))
_REPEAT_LOCK = threading.Lock()
_REPEAT: dict[float, set[str]] = {}
_REPEAT_MAX_KEYS = 4096

#: The registry is PERSISTED.  In memory alone it resets on every restart, so a
#: copied value could serve three fresh games after each restart and the defect
#: would return in slow motion.  The sidecar holds {z: (games, last_seen)} and
#: entries expire after REPEAT_TTL_S, so a long-dead value cannot haunt the gate.
REPEAT_STATE_PATH = os.environ.get("BLM_Z_REPEAT_STATE") or str(
    Path(__file__).resolve().parents[2] / "blm_v4" / "state" / "z_repeat_state.json")
REPEAT_TTL_S = float(os.environ.get("BLM_Z_REPEAT_TTL_S", "86400"))
_REPEAT_LOADED = False

#: Observation counters for the health payload: a gate that fires constantly is
#: a finding, not a background detail.
_STATS = {"degenerate": 0, "last_z": None, "last_game": None, "last_at": None}


def _repeat_load() -> None:
    """Load the sidecar once.  Fail-soft: an unreadable file means empty."""
    global _REPEAT_LOADED
    if _REPEAT_LOADED:
        return
    _REPEAT_LOADED = True
    try:
        raw = json.loads(Path(REPEAT_STATE_PATH).read_text())
        cutoff = time.time() - REPEAT_TTL_S
        for key, entry in (raw.get("values") or {}).items():
            games, seen = entry[0], float(entry[1])
            if seen < cutoff:
                continue
            _REPEAT[float(key)] = set(games)
    except (OSError, ValueError, TypeError, IndexError):
        pass


def _repeat_save() -> None:
    """Atomic write; a failure to persist must never break the gate."""
    try:
        # stamp with NOW: the TTL then means "forget a value the gate has not
        # touched in REPEAT_TTL_S", not "expire everything at the next write"
        stamped = time.time()
        values = {str(k): [sorted(v), stamped]
                  for k, v in _REPEAT.items() if v}
        path = Path(REPEAT_STATE_PATH)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_text(json.dumps({"values": values}, sort_keys=True))
        os.replace(tmp, path)
    except (OSError, ValueError, TypeError):
        pass


def note_degenerate(z: Optional[float], game_key: Any) -> None:
    """Record that the guard refused a value (for the health payload)."""
    with _REPEAT_LOCK:
        _STATS["degenerate"] += 1
        _STATS["last_z"] = _f(z)
        _STATS["last_game"] = str(game_key or "").split("#", 1)[0]
        _STATS["last_at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def is_degenerate(z: Optional[float], game_key: Any) -> bool:
    """Read-only twin of :func:`is_repeated` — would this value be refused?

    Display paths use this so showing a number never *consumes* a slot in the
    registry the betting lane gates on: a rendered board must not be able to
    push a value to the limit and cause the lane to refuse it.
    """
    value = _f(z)
    if value is None:
        return False
    key = round(value, 6)
    base = str(game_key or "").split("#", 1)[0]
    with _REPEAT_LOCK:
        _repeat_load()
        served = _REPEAT.get(key)
        if not served or base in served:
            return False
        return len(served) >= Z_REPEAT_LIMIT


def degenerate_stats() -> dict:
    """In-process counters since this server started."""
    with _REPEAT_LOCK:
        return dict(_STATS)


def is_repeated(z: Optional[float], game_key: Any) -> bool:
    """True when this exact z has already been served to enough OTHER games.

    ``game_key`` is the game identity the value is being produced for (a base
    ``source_game_id``).  The first ``Z_REPEAT_LIMIT`` distinct games are
    accepted (a genuine tie is conceivable); the next distinct game is
    rejected, because by then the value is demonstrably not per-game.
    Repeat calls for the SAME game are idempotent and never rejected -- one
    game legitimately re-reads its own z every tick.
    """
    value = _f(z)
    if value is None:
        return False
    key = round(value, 6)
    base = str(game_key or "").split("#", 1)[0]
    with _REPEAT_LOCK:
        _repeat_load()
        served = _REPEAT.get(key)
        if served is None:
            if len(_REPEAT) >= _REPEAT_MAX_KEYS:
                _REPEAT.clear()
            _REPEAT[key] = {base}
            _repeat_save()
            return False
        if base in served:
            return False
        if len(served) >= Z_REPEAT_LIMIT:
            return True
        served.add(base)
        _repeat_save()
        return False


def clear_repeat_state() -> None:
    """Test/ops helper: forget which values have been served."""
    global _REPEAT_LOADED
    with _REPEAT_LOCK:
        _REPEAT.clear()
        _REPEAT_LOADED = True   # do not reload the sidecar behind a clear()
        for k in ("degenerate", "last_z", "last_game", "last_at"):
            _STATS[k] = 0 if k == "degenerate" else None


#: Operationally the period is the only bucket component the lane's row lacks.
#: Inside the z band (75-92) analytics show period 4 in 20,902 of 20,940 rows
#: (99.8 %), so deriving it from progress is safe there and only there.
PERIOD_EDGES = ((25.0, 1), (50.0, 2), (75.0, 3), (float("inf"), 4))


def _f(v: Any) -> Optional[float]:
    if v is None or isinstance(v, bool):
        return None
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) else None


def period_for(progress_pct: Any) -> Optional[int]:
    prog = _f(progress_pct)
    if prog is None:
        return None
    for edge, period in PERIOD_EDGES:
        if prog < edge:
            return period
    return 4


#: The projection's own label, mapped to the bucket suffix.  Preferred when present:
#: it is the batch's own source of truth, so there is ONE z definition, not two.
PERIOD_LABELS = {"1ST": 1, "2ND": 2, "3RD": 3, "4TH": 4}


def period_from_label(label: Any) -> Optional[int]:
    if not label:
        return None
    return PERIOD_LABELS.get(str(label).strip()[:3].upper())


def bucket_key(classification: Any, progress_pct: Any,
               period_label: Any = None) -> Optional[str]:
    """``CLASS|Qn`` — from the projection's label when given, else from progress."""
    period = period_from_label(period_label)
    if period is None:
        period = period_for(progress_pct)
    if period is None:
        return None
    return f"{classification or 'UNK'}|Q{period}"


def residual(line: Any, projected_final: Any) -> Optional[float]:
    ln, pf = _f(line), _f(projected_final)
    if ln is None or pf is None:
        return None
    return ln - pf


def mean_std(n: int, s: float, ss: float) -> tuple[int, Optional[float], Optional[float]]:
    """(n, mean, sample std) — the SAME estimator ``deviation._mean_std`` uses."""
    if n <= 0:
        return 0, None, None
    mean = s / n
    if n < 2:
        return n, mean, None
    var = (ss - (s * s) / n) / (n - 1)
    if var < 0.0:
        var = 0.0
    return n, mean, math.sqrt(var)


def prior_stats(db_path: str, key: str, before_ts: str, *,
                now: Optional[float] = None,
                ttl_s: float = CACHE_TTL_S) -> tuple[int, Optional[float], Optional[float]]:
    """Cold bucket (n, mean, std) over residuals STRICTLY earlier than ``before_ts``.

    Cached per (db, key) for ``ttl_s``.  A cached read is "as of a minute ago",
    which is the honest granularity: the batch that feeds this table trails by
    hours, so second-level precision would be fiction anyway.
    """
    now = time.monotonic() if now is None else now
    hit = _CACHE.get((db_path, key))
    if hit and (now - hit[0]) < ttl_s:
        return hit[1], hit[2], hit[3]
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    try:
        conn.execute("PRAGMA query_only=1")
        row = conn.execute(
            """SELECT COUNT(*), COALESCE(SUM(market_trajectory_residual), 0),
                      COALESCE(SUM(market_trajectory_residual
                                   * market_trajectory_residual), 0)
                 FROM deviation_residuals
                WHERE benchmark_key = ? AND captured_at < ?""",
            (key, before_ts)).fetchone()
    except sqlite3.Error:
        return 0, None, None
    finally:
        conn.close()
    n, mean, std = mean_std(int(row[0]), float(row[1]), float(row[2]))
    _CACHE[(db_path, key)] = (now, n, mean, std)
    return n, mean, std


def _fair_cache_path(db_path: str) -> Path:
    return Path(db_path).resolve().parent / "blm_v4" / "state" / "fair_bucket_stats.json"


def fair_prior_stats(db_path: str, key: str, *,
                    now: Optional[float] = None,
                    ttl_s: float = FAIR_CACHE_TTL_S
                    ) -> tuple[int, Optional[float], Optional[float]]:
    """Cold bucket (n, mean, std) over ``line - fair_total`` for one CLASS|Qn.

    Sourced from ``clean_projections`` (which carries both ``live_total_line``
    and ``fair_total``), cached in memory and persisted to a JSON sidecar so a
    restart does not re-scan ~2M rows per bucket.  Returns (0, None, None) on
    any failure (corrupt DB, missing column, empty bucket) so a missing
    benchmark can never manufacture a signal.
    """
    now = time.monotonic() if now is None else now
    cache_key = (db_path, key)
    with _FAIR_LOCK:
        hit = _FAIR_MEM.get(cache_key)
        if hit and (now - hit[0]) < ttl_s:
            return hit[1], hit[2], hit[3]
        filedata = _FAIR_FILE_MEM.get(db_path)
        if filedata is None:
            p = _fair_cache_path(db_path)
            try:
                filedata = json.loads(p.read_text()) if p.exists() else {}
            except Exception:
                filedata = {}
            _FAIR_FILE_MEM[db_path] = filedata
        entry = filedata.get(key)
        if (entry and (time.time() - float(entry.get("computed_at", 0))) < ttl_s):
            _FAIR_MEM[cache_key] = (now, int(entry["n"]), float(entry["mean"]),
                                    float(entry["std"]))
            return int(entry["n"]), float(entry["mean"]), float(entry["std"])
        # compute
        cls, qn = key.split("|", 1)
        qnum = int(qn[1:]) if qn.startswith("Q") and qn[1:].isdigit() else None
        label = _FAIR_Q_LABEL.get(qnum)
        n_out, mean_out, std_out = 0, None, None
        if label is not None:
            try:
                conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
                try:
                    conn.execute("PRAGMA query_only=1")
                    row = conn.execute(
                        """SELECT COUNT(*),
                                  COALESCE(SUM(live_total_line - fair_total), 0.0),
                                  COALESCE(SUM((live_total_line - fair_total)
                                               * (live_total_line - fair_total)), 0.0)
                             FROM clean_projections
                            WHERE classification = ?
                              AND fair_total IS NOT NULL
                              AND live_total_line IS NOT NULL
                              AND LOWER(period_label) = LOWER(?)""",
                        (cls, label)).fetchone()
                finally:
                    conn.close()
                n, s, ss = int(row[0]), float(row[1]), float(row[2])
                if n >= 2:
                    mean = s / n
                    var = (ss - (s * s) / n) / (n - 1)
                    if var < 0.0:
                        var = 0.0
                    std = math.sqrt(var)
                    if std > Z_EPS:
                        n_out, mean_out, std_out = n, mean, std
            except (sqlite3.Error, OSError, ValueError, TypeError):
                n_out, mean_out, std_out = 0, None, None
        _FAIR_MEM[cache_key] = (now, n_out, mean_out, std_out)
        if n_out >= 2 and mean_out is not None and std_out is not None:
            filedata[key] = {"computed_at": time.time(), "n": n_out,
                            "mean": mean_out, "std": std_out}
            _FAIR_FILE_MEM[db_path] = filedata
            try:
                p = _fair_cache_path(db_path)
                p.parent.mkdir(parents=True, exist_ok=True)
                tmp = p.with_suffix(".tmp")
                tmp.write_text(json.dumps(filedata))
                os.replace(tmp, p)
            except OSError:
                pass
        return n_out, mean_out, std_out


def z_for(db_path: str, *, live_total_line: Any, projected_final_total: Any,
          classification: Any, progress_pct: Any, captured_at: str,
          period_label: Any = None, fair: bool = False, **kw) -> Optional[dict]:
    """The live deviation for one observation, or None when it cannot be computed.

    ``fair=False`` (default, legacy): standardise line - projected_final_total
    against the trajectory bucket in ``deviation_residuals``.
    ``fair=True``: standardise line - projected_final_total against the fair
    bucket (line - fair_total over clean_projections).  This is the model
    the operator wants on the slate (market vs fair).
    """
    res = residual(live_total_line, projected_final_total)
    key = bucket_key(classification, progress_pct, period_label)
    if res is None or key is None:
        return None
    if fair:
        n, mean, std = fair_prior_stats(db_path, key)
    else:
        if not captured_at:
            return None
        n, mean, std = prior_stats(db_path, key, captured_at, **kw)
    if mean is None or std is None or std <= Z_EPS:
        return dict(z=None, residual=res, benchmark_key=key, n=n, mean=mean, std=std)
    return dict(z=round((res - mean) / std, 4), residual=res, benchmark_key=key,
                n=n, mean=mean, std=std)


def clear_cache() -> None:
    _CACHE.clear()
    _FAIR_MEM.clear()
    _FAIR_FILE_MEM.clear()
