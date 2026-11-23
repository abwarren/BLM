"""PACE REFERENCE WORKER — precomputed league references for /api/v4/live.

Background (diagnostic 2026-09-25): ``v4_live`` called
``competition_pace_reference`` and ``q3_pace_reference`` inline per request.
On the production database (blm_pokerbet.db, 9.4 GB, snapshots ≈ 2M rows)
the Q3 reference's whole-table GROUP BY takes minutes, so every cache-miss
request hung the sync worker pool and the dashboard froze on its initial
placeholders.  The scan cost is O(whole history) but its output only moves
when a game settles — exactly the profile the StatsWorker already serves
with a background worker + "last completed payload" route.

THE WORKER (this module) is the pace reference's spec for the shared
:class:`~blm_v4.live_analytics.reference_worker.ReferenceWorker`:

  * a daemon thread computes BOTH references from an OWN read-only
    connection — never a route thread, never the event loop, never the
    collector's connection;
  * ``should_scan`` is a cheap change-detector (MAX(rowid)-bounded reads)
    so a quiet box skips the scan entirely: the references can only move
    when a game settles or a new snapshot lands;
  * ``v4_live`` reads the last completed payload and NEVER computes one;
    until the first scan lands the route reports ``warmup: true`` with
    empty references — the alert layer's documented fail-closed behavior
    (no reference ⇒ no alert), honest and self-healing within one scan.

READ-ONLY: this worker opens blm_pokerbet.db with mode=ro only, writes
nothing, and touches no gate, threshold or model input — it only moves
WHERE the same numbers are computed, not WHAT they are.
"""
from __future__ import annotations

from pathlib import Path
from typing import Callable, Optional

from blm_v4.live_analytics.competition_pace import competition_pace_reference
from blm_v4.live_analytics.fingerprint_c5 import q3_pace_reference
from blm_v4.live_analytics.reference_worker import (
    ReferenceDatabase,
    ReferenceSpec,
    ReferenceWorker,
)

#: How often the worker re-checks for new data.  The scan itself only runs
#: when the change-detector says the settled population moved.
DEFAULT_SCAN_INTERVAL_S = 60.0

#: A completed payload older than this is re-scanned regardless (backstop
#: against a change-detector miss, mirroring StatsWorker's max_age).
DEFAULT_MAX_AGE_S = 900.0


def _build(conns) -> dict:
    """Both league references, from the worker's own read-only connection."""
    conn = conns[0]
    return {"pace": competition_pace_reference(conn),
            "q3": q3_pace_reference(conn)}


def _spec(db_path: Path) -> ReferenceSpec:
    return ReferenceSpec(
        name="pace_ref",
        thread_name="blm-pace-reference-worker",
        databases=(ReferenceDatabase(
            path=db_path,
            key_sql=(
                "SELECT COALESCE(MAX(rowid), 0) FROM games",
                "SELECT COALESCE(MAX(rowid), 0) FROM game_results",
                "SELECT COALESCE(MAX(rowid), 0) FROM snapshots",
            )),),
        build=_build,
        payload_keys=("pace", "q3"),
        log_fields=("pace", "q3"),
    )


class PaceReferenceWorker(ReferenceWorker):
    """Precompute both league references on a background thread.

    ``consumer`` (optional) is called under the worker's lock with each
    freshly computed ``(pace_reference, q3_reference)`` pair — the API
    module registers a setter so ``v4_live`` reads the latest completed
    payload without polling.
    """

    def __init__(self,
                 db_path: Path,
                 interval_s: float = DEFAULT_SCAN_INTERVAL_S,
                 max_age_s: float = DEFAULT_MAX_AGE_S,
                 log: Optional[Callable[..., None]] = None,
                 consumer: Optional[Callable] = None) -> None:
        self._db_path = Path(db_path)
        super().__init__(spec=_spec(self._db_path), interval_s=interval_s,
                         max_age_s=max_age_s, log=log, consumer=consumer)
