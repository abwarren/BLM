"""CGROUP PAGE-CACHE HYGIENE for the BLM server (2026-11-29).

THE PROBLEM, MEASURED — NOT A LEAK.  ``blm-server`` was thought to be growing
~250 MB/h: its cgroup ``memory.current`` climbed from ~3.6 GB at start to the
5 GiB ``MemoryHigh`` in about 9 h, and then wedged (main thread in ``D``, every
request timing out for hours while the unit still reported ``active``).
Decomposing the cgroup showed no heap growth at all::

    memory.current   3.78 GB
      anon            0.69 GB   <- the process's heap, flat all day
      file            3.03 GB   <- clean page cache from reading the databases
      kernel          0.04 GB

``blm_pokerbet.db`` is 35 GB and ``blm_metrics_clean.db`` is 9.9 GB, and the
server's workers scan them.  Every page read for those scans is charged to this
unit's cgroup, so the unit looks like it is "growing" while the pages are clean,
reclaimable ``inactive_file``.  At ``MemoryHigh`` the kernel does reclaim them —
but the worker reads the same tables again while it reclaims, and the process
ends up thrashing inside ``mem_cgroup_handle_over_high`` instead of making
progress.  That is a WEDGE, not an OOM kill, which is exactly why
``Restart=always`` never fired for it.

THE FIX.  ``posix_fadvise(POSIX_FADV_DONTNEED)`` on the database files drops
those clean cached pages.  Nothing is lost: the data is on NVMe, and the next
read simply re-populates the cache.  It is unprivileged — no root, no
``/proc/sys/vm/drop_caches`` — and scoped to THIS unit's files.  Measured on the
live unit: 3.76 GB -> 0.79 GB, ``anon`` untouched.

It runs only above ``threshold_ratio`` of the unit's ``MemoryHigh``, so the hot
working set stays cached during normal operation and the trim happens when the
unit is actually filling up, never on a fixed "drop everything" schedule.
"""
from __future__ import annotations

import os
import threading
import time
from pathlib import Path
from typing import Any, Iterable, Optional

#: ``os.POSIX_FADV_DONTNEED`` exists on Linux; the literal is the same value.
_FADV_DONTNEED = getattr(os, "POSIX_FADV_DONTNEED", 4)

#: How often the check runs.  Cheap: two small file reads and, when under the
#: threshold, nothing else.  180 s because the cache can regrow fast: a single
#: worker scan re-read 3.0 GB of blm_pokerbet.db in ~20 min on 2026-11-29.
DEFAULT_INTERVAL_S = 180.0
#: Trim once ``memory.current`` reaches this fraction of ``MemoryHigh``
#: (4.8 GiB of the 8 GiB ceiling), leaving room for one scan's worth of
#: regrowth before the next check without ever approaching the hard cap.
DEFAULT_THRESHOLD_RATIO = 0.6


def cgroup_dir(pid: Optional[int] = None) -> Optional[Path]:
    """The cgroup-v2 directory of ``pid`` (default: this process), or None."""
    try:
        text = Path(f"/proc/{pid or 'self'}/cgroup").read_text(encoding="utf-8")
    except OSError:
        return None
    for line in text.splitlines():
        # cgroup v2 is the single "0::<path>" entry
        if line.startswith("0::"):
            return Path("/sys/fs/cgroup") / line[3:].lstrip("/")
    return None


def release_page_cache(paths: Iterable[Path]) -> list[str]:
    """``fadvise(DONTNEED)`` every readable file in ``paths``.

    Returns the files actually advised.  A missing file is skipped silently:
    the databases exist only in the runtime data root, and a caller listing
    several possible paths must not fail on the absent ones.
    """
    advised: list[str] = []
    for p in paths:
        try:
            fd = os.open(str(p), os.O_RDONLY)
        except OSError:
            continue
        try:
            os.posix_fadvise(fd, 0, 0, _FADV_DONTNEED)
            advised.append(str(p))
        except OSError:
            pass
        finally:
            os.close(fd)
    return advised


class CacheTrimmer:
    """Daemon that keeps the unit's charged page cache below ``MemoryHigh``.

    The trigger is the unit's OWN cgroup, not host RAM: other processes (the
    collector's browsers) are not this unit's responsibility, and the ceiling
    that wedged the server is ``memory.high`` on this cgroup.
    """

    def __init__(self, paths: Iterable[Path], interval_s: float = DEFAULT_INTERVAL_S,
                 threshold_ratio: float = DEFAULT_THRESHOLD_RATIO,
                 log: Any = None, cgroup: Optional[Path] = None) -> None:
        self._paths = [Path(p) for p in paths]
        self._interval_s = max(30.0, float(interval_s))
        self._ratio = min(0.95, max(0.10, float(threshold_ratio)))
        self._log = log
        #: Resolved once: the unit's cgroup never moves under a running process.
        self._dir = Path(cgroup) if cgroup else cgroup_dir()
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._trims = 0
        self._last: Optional[dict] = None

    # ── cgroup readings ─────────────────────────────────────────────────
    def _read(self, name: str) -> Optional[int]:
        if self._dir is None:
            return None
        try:
            raw = (self._dir / name).read_text(encoding="utf-8").strip()
        except OSError:
            return None
        if raw == "max":
            return None
        try:
            return int(raw)
        except ValueError:
            return None

    def pressure(self) -> tuple[Optional[int], Optional[int]]:
        """``(memory.current, ceiling)``; either may be None if unavailable.

        The ceiling is ``memory.high`` — the soft limit that throttles reclaim
        and therefore the one that wedged the unit — falling back to
        ``memory.max`` when the unit has no soft limit set.
        """
        ceiling = self._read("memory.high")
        if ceiling is None:
            ceiling = self._read("memory.max")
        return self._read("memory.current"), ceiling

    # ── one pass ────────────────────────────────────────────────────────
    def run_once(self, force: bool = False) -> dict:
        """Trim if over the threshold (or ``force``); return what happened.

        ``freed_mb`` is measured as the drop in ``memory.current``, so the
        number is the unit's real relief rather than a claim about the files.
        """
        before, high = self.pressure()
        out: dict = {"current_mb": round(before / 1048576, 1) if before else None,
                     "high_mb": round(high / 1048576, 1) if high else None,
                     "threshold_mb": (round(high * self._ratio / 1048576, 1)
                                      if high else None),
                     "trimmed": False, "freed_mb": 0.0, "files": []}
        if high is None or before is None:
            out["skipped"] = "no_ceiling"
            self._last = out
            return out
        if not force and before < high * self._ratio:
            out["skipped"] = "under_threshold"
            self._last = out
            return out
        out["files"] = release_page_cache(self._paths)
        after, _ = self.pressure()
        if after is not None and before is not None:
            out["freed_mb"] = round(max(0, before - after) / 1048576, 1)
            out["current_mb"] = round(after / 1048576, 1)
        out["trimmed"] = True
        self._trims += 1
        self._last = out
        if self._log is not None:
            self._log.info("cache_trim", freed_mb=out["freed_mb"],
                           current_mb=out["current_mb"], high_mb=out["high_mb"],
                           n_files=len(out["files"]))
        return out

    # ── lifecycle ───────────────────────────────────────────────────────
    def status(self) -> dict:
        return {"trims": self._trims, "interval_s": self._interval_s,
                "threshold_ratio": self._ratio,
                "cgroup": str(self._dir) if self._dir else None,
                "last": self._last}

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                self.run_once()
            except Exception:                      # noqa: BLE001 — never kill the server
                if self._log is not None:
                    self._log.warning("cache_trim_failed", exc_info=True)
            self._stop.wait(self._interval_s)

    def start(self) -> "CacheTrimmer":
        if self._thread and self._thread.is_alive():
            return self
        self._thread = threading.Thread(target=self._loop,
                                        name="blm-cache-trimmer", daemon=True)
        self._thread.start()
        return self

    def stop(self, timeout: float = 2.0) -> None:
        self._stop.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=timeout)
