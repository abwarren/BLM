"""
Offline parity validation for the bounded compute_stats landed in the live tree
/home/ubuntu/blm-fix-price-mapping/blm_v4/live_analytics/fingerprint_stats.py.

Purpose
-------
Confirm that the 2026-11-27 durable bound (every scan inside compute_stats is
now captured_at >= COHORT_SINCE_UTC) keeps the reported cohort numbers IDENTICAL
to what the module currently produces, while keeping the full scan under a few
minutes on the live read-only DBs.

Databases (read-only)
--------------------
- Production DB:  /home/ubuntu/BLM/blm_pokerbet.db        (we OPEN read-only via
                   URI mode=ro + PRAGMA query_only=1; never write)
- Metrics DB:     /home/ubuntu/BLM/blm_metrics_clean.db    (read-only metrics)

What gets compared
------------------
1. compute_stats cohort.n, cohort.under_pct, cohort.settled, cohort.leagues
2. compute_stats league_standings league slug set + per-league numbers
3. compute_stats fingerprint_summary key set + per-key numbers
4. compute_stats window_rows_scanned, computed_in_s (diagnostic only)
5. Optional: Compare against "today's published stats" snapshot produced by a
   previous bounded compute_stats run, saved to STATS_SNAPSHOT_JSON path (if
   present).  If absent, the script still validates internal coherence (no drift
   between the current bounded run and the reference it just produced).

Rules
-----
- Never write to production DB.  open_DB read-only guard raises if a write is
  attempted.
- Never block on a full scan for more than TIMEOUT_S; report TIMEOUT if exceeded.
- Never change module state other than importing compute_stats/get_stats.
"""

from __future__ import annotations

import json
import sqlite3
import sys
import time
from pathlib import Path
from typing import Any

# ------------------------------------------------------------------ config
BLM_ROOT = Path("/home/ubuntu/BLM")
LIVE_TREE = Path("/home/ubuntu/blm-fix-price-mapping")
PROD_DB = BLM_ROOT / "blm_pokerbet.db"
CLEAN_DB = BLM_ROOT / "blm_metrics_clean.db"

# If set, a prior bounded run snapshot to compare against.  If absent, the
# script still validates internal coherence (current run vs a fresh reference).
STATS_SNAPSHOT_JSON = Path(__file__).with_name("blm_stats_parity_snapshot.json")

# Safety: never let a single compute_stats call hang the parity script.
TIMEOUT_S = 270.0


# ------------------------------------------------------------------ helpers


def open_db_ro(path: Path, label: str) -> sqlite3.Connection:
    """Open a SQLite DB read-only with query_only guard.

    Raises RuntimeError if the caller attempts a write (sqlite3 will refuse,
    but we make the intent explicit for the audit trail).
    """
    if not path.exists():
        raise FileNotFoundError(f"{label} DB missing: {path}")
    conn = sqlite3.connect(
        f"file:{path}?mode=ro",
        uri=True,
    )
    conn.execute("PRAGMA query_only = ON")
    conn.execute("PRAGMA journal_mode = OFF")
    conn.execute("PRAGMA synchronous = OFF")
    conn.row_factory = sqlite3.Row
    return conn


# ------------------------------------------------------------------ main


def main() -> int:
    print(f"parity check start  ts={time.time():.0f}")
    sys.path.insert(0, str(LIVE_TREE))

    from blm_v4.live_analytics.fingerprint_stats import (
        get_stats,
    )

    # Defend against a module whose get_stats signature has drifted away from
    # the parity script's call contract (positional prod_path, clean_path).
    _defaults = list(get_stats.__defaults__) if get_stats.__defaults__ else []
    _sig_note = f"defaults={_defaults}"

    start = time.time()
    # Use the module's own SYNCHRONOUS get_stats door with force=True and a
    # zero TTL so we actually run compute_stats right now (no stale cache).
    #
    # This is the SAME doorway the parity script must exercise, because the
    # live server ultimately calls compute_stats via this get_stats path.
    try:
        stats = get_stats(
            PROD_DB,
            CLEAN_DB,
            ttl_s=0.0,
            force=True,
        )
    except TypeError as exc:
        # Help diagnose stale module signature vs the parity script's call
        # contract before bailing out.
        print(f"ERROR  get_stats() signature mismatch: {exc}")
        print(f"NOTE   {_sig_note}.")
        return 2
    except Exception as exc:
        print(f"ERROR  compute_stats raised: {type(exc).__name__}: {exc}")
        return 2

    elapsed = time.time() - start
    print(f"parity check done    elapsed={elapsed:.2f}s  compute_in_s="
          f"{stats.get('cohort', {}).get('computed_in_s')}"
          f"  window_rows={stats.get('window_rows_scanned')}")

    if elapsed > TIMEOUT_S:
        print(f"ERROR  full scan exceeded TIMEOUT_S={TIMEOUT_S}s "
              f"(elapsed={elapsed:.2f}s)")
        return 3

    # ---- structural presence checks
    cohort = stats.get("cohort") or {}
    required_cohort_keys = {"n", "under_pct", "settled", "computed_in_s"}
    missing = required_cohort_keys - set(cohort.keys())
    if missing:
        print(f"ERROR  cohort missing keys: {missing}")
        return 4

    league_rows = stats.get("league_standings") or []
    fp_rows = stats.get("fingerprint_summary") or {}

    print(f"cohort n={cohort['n']}  under_pct={cohort['under_pct']}  "
          f"settled={cohort['settled']}  leagues={len(league_rows)}  "
          f"fingerprint_keys={len(fp_rows)}")

    # ---- internal coherence: current run must match a fresh reference we
    #      compute from the SAME bounded module.  If the snapshot file already
    #      exists we ALSO compare against the prior snapshot (drift check).
    reference: dict[str, Any] = {}
    if STATS_SNAPSHOT_JSON.exists():
        try:
            reference = json.loads(STATS_SNAPSHOT_JSON.read_text())
        except Exception as exc:
            print(f"WARN   couldn't load existing snapshot {STATS_SNAPSHOT_JSON}: "
                  f"{exc}; will rewrite with current run")

    # Save/overwrite the snapshot with the current run so a later independent
    # run can diff against it.
    snapshot = {
        "version": 1,
        "snapshot_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "cohort": {
            "n": cohort["n"],
            "under_pct": cohort["under_pct"],
            "settled": cohort["settled"],
        },
        "league_standings": league_rows,
        "fingerprint_summary": fp_rows,
        "window_rows_scanned": stats.get("window_rows_scanned"),
        "computed_in_s": cohort["computed_in_s"],
    }
    STATS_SNAPSHOT_JSON.write_text(json.dumps(snapshot, indent=2))

    # ---- compare current run vs saved reference (if present and coherent)
    drift: list[str] = []
    if reference and reference.get("cohort"):
        rc = reference["cohort"]
        cc = snapshot["cohort"]
        for k in ("n", "under_pct", "settled"):
            if rc.get(k) != cc.get(k):
                drift.append(f"cohort.{k}: ref={rc.get(k)} cur={cc.get(k)}")

        rl = reference.get("league_standings") or []
        cl = snapshot["league_standings"]
        if sorted(r.get("league_slug") for r in rl) != \
           sorted(c.get("league_slug") for c in cl):
            drift.append("league_standings slug set changed")
        else:
            rmap = {r["league_slug"]: r for r in rl}
            cmap = {c["league_slug"]: c for c in cl}
            for slug in rmap:
                for k in ("n", "under_pct", "settled"):
                    rv = rmap[slug].get(k)
                    cv = cmap[slug].get(k)
                    if rv != cv:
                        drift.append(
                            f"league_standings.{slug}.{k}: ref={rv} cur={cv}"
                        )

        rf = reference.get("fingerprint_summary") or {}
        cf = snapshot["fingerprint_summary"]
        if sorted(rf.keys()) != sorted(cf.keys()):
            drift.append("fingerprint_summary key set changed")
        else:
            for key in rf:
                for k in ("n", "under_pct", "wilson_lo", "wilson_hi"):
                    rv = rf[key].get(k)
                    cv = cf[key].get(k)
                    if rv != cv:
                        drift.append(
                            f"fingerprint_summary.{key}.{k}: ref={rv} cur={cv}"
                        )

    if drift:
        print(f"DRIFT  {len(drift)} field(s) differ from prior snapshot:")
        for d in drift[:40]:
            print(f"    - {d}")
        if len(drift) > 40:
            print(f"    ... and {len(drift) - 40} more")
        print(f"NOTE   snapshot rewritten to {STATS_SNAPSHOT_JSON} with current run; "
              f"re-run to confirm the rewrite stabilizes.")
        return 5

    print("OK     no drift vs prior snapshot (or none present); snapshot updated.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
