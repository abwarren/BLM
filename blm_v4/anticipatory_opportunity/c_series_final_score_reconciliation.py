"""C-SERIES FINAL SCORE DATABASE RECONCILIATION (LOCAL, READ-ONLY).

Research-only script. It:
1. Loads the historical C-series trigger population (281 CLEAN triggers).
2. Joins each trigger to blm_pokerbet.db.game_results (read-only) to
   recover the authoritative final score.
3. Reports coverage, conflicts vs the frozen shadow artifact, and
   C1/C2/C3/C5/R2 outcome tables using the raw final total.
4. Cross-checks against blm_metrics_clean.db to explain the previous
   low outcome coverage.

No database writes, no production changes.
"""
from __future__ import annotations

import csv
import json
import math
import sqlite3
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TRIGGERS_CSV = ROOT / "analysis/c_series_per_game_triggers_2026-12-30.csv"
RAW_DB = ROOT / "blm_pokerbet.db"
CLEAN_DB = ROOT / "blm_metrics_clean.db"
OUT_JSON = ROOT / "analysis/c_series_final_score_reconciliation_2026-12-30.json"


def fnum(x):
    if x in ("", None):
        return None
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) else None


def status_of(r):
    rr = fnum(r.get("req_ratio"))
    rec = fnum(r.get("recent3_minus_act"))
    q3 = fnum(r.get("q3_ratio"))
    out = {}
    out["C1"] = "UNAVAILABLE" if rr is None else ("TRUE" if 1.10 <= rr < 1.20 else "FALSE")
    out["C2"] = "UNAVAILABLE" if rec is None else ("TRUE" if rec <= -0.5 else "FALSE")
    if rr is None or q3 is None:
        out["C3"] = out["C5"] = "UNAVAILABLE"
    else:
        out["C3"] = "TRUE" if (rr > 1.04 and q3 < 1.0) else "FALSE"
        out["C5"] = "TRUE" if (rr > 1.10 and q3 < 1.0) else "FALSE"
    out["R2"] = "UNAVAILABLE" if q3 is None else ("TRUE" if q3 < 0.90 else "FALSE")
    return out


def main():
    rows = list(csv.DictReader(TRIGGERS_CSV.open()))
    assert len(rows) == 281, f"expected 281 triggers, got {len(rows)}"

    # --- raw DB join ---------------------------------------------------
    raw = sqlite3.connect(f"file:{RAW_DB}?mode=ro", uri=True)
    raw.execute("PRAGMA query_only=ON")
    raw_rows = 0
    missing = 0
    class_mismatch = 0
    status_bad = 0
    final_null = 0
    conflicts = []
    for r in rows:
        rr = raw.execute(
            "SELECT classification, final_home, final_away, final_total, "
            "result_at, final_result_status FROM game_results "
            "WHERE source_game_id=?", (r["gid"],),
        ).fetchone()
        if rr is None:
            missing += 1
            continue
        cls, fh, fa, ft, ra, st = rr
        raw_rows += 1
        if cls != r["provider"]:
            class_mismatch += 1
        if st != "OK":
            status_bad += 1
        if ft is None:
            final_null += 1
        r["raw_classification"] = cls
        r["raw_final_home"] = fh
        r["raw_final_away"] = fa
        r["raw_final_total"] = ft
        r["raw_result_at"] = ra
        r["raw_status"] = st
        line = float(r["line"])
        r["raw_outcome"] = "under" if ft < line else ("over" if ft > line else "push")
        shadow_ft = fnum(r.get("ft"))
        if shadow_ft is not None and int(shadow_ft) != int(ft):
            conflicts.append({
                "gid": r["gid"],
                "shadow_ft": int(shadow_ft),
                "raw_ft": int(ft),
                "trigger_line": line,
                "shadow_outcome": r.get("outcome"),
                "raw_outcome": r["raw_outcome"],
            })
    raw.close()

    # --- clean DB cross-check ------------------------------------------
    clean = sqlite3.connect(f"file:{CLEAN_DB}?mode=ro", uri=True)
    clean.execute("PRAGMA query_only=ON")
    clean_present = 0
    clean_final_null = 0
    for r in rows:
        rr = clean.execute(
            "SELECT final_total, final_result_status FROM clean_games "
            "WHERE source_game_id=?", (r["gid"],),
        ).fetchone()
        if rr is not None:
            clean_present += 1
            if rr[0] is None:
                clean_final_null += 1
    clean_final_counts = clean.execute(
        "SELECT classification, COUNT(*) FROM clean_games "
        "WHERE final_total IS NOT NULL GROUP BY classification",
    ).fetchall()
    clean.close()

    # --- outcome tables ------------------------------------------------
    conds = ["C1", "C2", "C3", "C5", "R2"]
    outcome_tables = {}
    for c in conds:
        tr = [r for r in rows if status_of(r)[c] == "TRUE"]
        u = sum(1 for r in tr if r["raw_outcome"] == "under")
        o = sum(1 for r in tr if r["raw_outcome"] == "over")
        p = sum(1 for r in tr if r["raw_outcome"] == "push")
        outcome_tables[c] = {
            "triggers": len(tr),
            "under": u,
            "over": o,
            "push": p,
            "under_pct": (100.0 * u / len(tr)) if tr else None,
        }

    # shadow-based (original) for comparison
    shadow_tables = {}
    for c in conds:
        tr = [r for r in rows if status_of(r)[c] == "TRUE"]
        u = sum(1 for r in tr if r.get("outcome") == "under")
        o = sum(1 for r in tr if r.get("outcome") == "over")
        p = sum(1 for r in tr if r.get("outcome") == "push")
        shadow_tables[c] = {
            "triggers": len(tr),
            "under": u,
            "over": o,
            "push": p,
            "under_pct": (100.0 * u / len(tr)) if tr else None,
        }

    overall = {
        "raw": dict(Counter(r["raw_outcome"] for r in rows)),
        "shadow": dict(Counter(r.get("outcome") for r in rows)),
    }

    result = {
        "trigger_count": len(rows),
        "unique_canonical_games": len({r["gid"] for r in rows}),
        "raw_db_join": {
            "matched": raw_rows,
            "missing": missing,
            "classification_mismatches": class_mismatch,
            "non_ok_status": status_bad,
            "null_final_total": final_null,
            "coverage_pct": 100.0 * raw_rows / len(rows),
        },
        "clean_db_cross_check": {
            "trigger_games_present": clean_present,
            "trigger_games_with_null_final": clean_final_null,
            "clean_final_totals_by_classification": {
                cls: n for cls, n in clean_final_counts
            },
        },
        "conflicts_raw_vs_shadow": {
            "count": len(conflicts),
            "games": conflicts,
        },
        "outcome_tables_raw_final": outcome_tables,
        "outcome_tables_shadow_original": shadow_tables,
        "overall_outcomes": overall,
    }

    OUT_JSON.write_text(json.dumps(result, indent=2))
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
