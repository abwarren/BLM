"""LINE REFERENCE WORKER — precomputed league AVERAGE LINE + per-game first
line for ``/api/v4/live``.

The LINE-MOVEMENT VOLATILITY trade leg (``docs/rag/15_EDGE_FINDINGS.md``
§15.8, ``blm_v4.trade_window.trade_move_reason``) needs, per served game, its
FIRST-captured live total line and its competition's average of those.  The
per-competition average is a whole-table scan of ``clean_observations``
(``blm_metrics_clean.db``, ≈4 GB) — far too expensive for the 5 s dashboard
poll, and it would hang the sync worker pool exactly as the Q3 pace scan once
did.  This worker is the line reference's spec for the shared
:class:`~blm_v4.live_analytics.reference_worker.ReferenceWorker`:

  * a daemon thread computes the reference from OWN read-only connections —
    never a route thread, never the event loop, never the collector's
    connection;
  * ``should_scan`` is a cheap change-detector (MAX(rowid) on
    ``clean_observations`` and on ``games``) so a quiet box skips the scan
    entirely: the reference can only move when a new observation lands or a
    game's competition slug changes;
  * ``v4_live`` reads the last completed payload and NEVER computes one;
    until the first scan lands the route serves an empty reference — the
    trade leg's documented fail-CLOSED behaviour (no reference ⇒ no flat
    proof ⇒ no trade), honest and self-healing within one scan.

READ-ONLY: both databases are opened ``mode=ro`` only, writes nothing, and
touches no gate, threshold or model input — it only moves WHERE the same
numbers are computed, not WHAT they are.  FAIL SOFT: a scan error keeps the
last good payload, is logged, and never raises out of the loop.
"""
from __future__ import annotations

from pathlib import Path
from typing import Callable, Optional

from blm_v4.live_analytics.line_reference import (build_reference,
                                                  game_slug_map)
from blm_v4.live_analytics.reference_worker import (
    ReferenceDatabase,
    ReferenceSpec,
    ReferenceWorker,
)

#: How often the worker re-checks for new data.  The scan itself only runs
#: when the change-detector says the population moved.
DEFAULT_SCAN_INTERVAL_S = 60.0

#: A completed payload older than this is re-scanned regardless (backstop
#: against a change-detector miss, mirroring PaceReferenceWorker's max_age).
DEFAULT_MAX_AGE_S = 900.0


def _build(conns) -> dict:
    """The league average line + per-game first line."""
    metrics_conn, games_conn = conns
    return build_reference(metrics_conn, game_slug_map(games_conn))


def _spec(metrics_db: Path, games_db: Path) -> ReferenceSpec:
    return ReferenceSpec(
        name="line_ref",
        thread_name="blm-line-reference-worker",
        databases=(
            ReferenceDatabase(
                path=metrics_db,
                key_sql=("SELECT COALESCE(MAX(rowid), 0) "
                         "FROM clean_observations",),
                timeout_s=60.0),
            ReferenceDatabase(
                path=games_db,
                key_sql=("SELECT COALESCE(MAX(rowid), 0) FROM games",)),
        ),
        build=_build,
        payload_keys=("avg", "open"),
        log_fields=("avg", "open"),
    )


class LineReferenceWorker(ReferenceWorker):
    """Precompute the league average line + per-game first line on a daemon
    thread.

    ``consumer`` (optional) is called under the worker's lock with each
    freshly computed ``(avg, open_map)`` pair — the API module registers a
    setter so ``v4_live`` reads the latest completed payload without polling.
    """

    def __init__(self,
                 metrics_db_path: Path,
                 games_db_path: Path,
                 interval_s: float = DEFAULT_SCAN_INTERVAL_S,
                 max_age_s: float = DEFAULT_MAX_AGE_S,
                 log: Optional[Callable[..., None]] = None,
                 consumer: Optional[Callable] = None) -> None:
        self._metrics_db = Path(metrics_db_path)
        self._games_db = Path(games_db_path)
        super().__init__(spec=_spec(self._metrics_db, self._games_db),
                         interval_s=interval_s, max_age_s=max_age_s,
                         log=log, consumer=consumer)
