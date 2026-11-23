"""Per-attempt stage timing for the execution path.

The executor records an OUTCOME per attempt but never how long each stage
took, so a miss cannot be distinguished from a slow DOM wait: "the price
moved" and "the page took six seconds to resolve" produced the same
FAILED row.  A ``StageTimer`` records named laps in milliseconds and is
cheap enough to keep in the hot path.

Stages are recorded as ELAPSED SINCE THE PREVIOUS MARK, so consecutive
``mark()`` calls always sum to the total — no stage can hide time that was
spent outside it.

    t = StageTimer()
    ...connect...
    t.mark("navigate")      # ms spent connecting/navigating
    ...resolve...
    t.mark("market")        # ms spent resolving the live market
    t.stages                # {"navigate": 212.4, "market": 87.1, ...}

Failure to record timing must NEVER fail a placement, so every helper here
is exception-free by construction (no I/O, no locks, no parsing).
"""
from __future__ import annotations

import time
from typing import Dict, Optional

#: the stage names the execution path reports, in pipeline order.  Kept as a
#: constant so the ledger, the tests and the dashboard agree on spelling.
STAGES = ("navigate", "market", "stake", "click", "response")


class StageTimer:
    """Collects named laps, in milliseconds, for ONE attempt."""

    def __init__(self, *, clock=time.perf_counter) -> None:
        self._clock = clock
        self._start = clock()
        self._last = self._start
        self.stages: Dict[str, float] = {}
        self._marks = 0

    def mark(self, name: str) -> float:
        """Record the lap that just ended as ``name``; return it in ms."""
        now = self._clock()
        lap_ms = max(0.0, (now - self._last) * 1000.0)
        self._last = now
        self._marks += 1
        # A repeated name is a RETRY of the same stage within one attempt:
        # accumulate rather than overwrite, so the totals stay honest.
        self.stages[name] = round(self.stages.get(name, 0.0) + lap_ms, 1)
        return lap_ms

    def total_ms(self) -> float:
        return round(max(0.0, (self._clock() - self._start) * 1000.0), 1)

    def snapshot(self) -> dict:
        """A JSON-safe copy for the ledger, plus the attempt total."""
        out = dict(self.stages)
        out["total"] = self.total_ms()
        out["marks"] = self._marks
        return out


def timed_stages(timer: Optional[StageTimer]) -> Optional[dict]:
    """``timer.snapshot()``, or None — never raises (timing is optional)."""
    if timer is None:
        return None
    try:
        return timer.snapshot()
    except Exception:  # noqa: BLE001 — instrumentation must not break a bet
        return None
