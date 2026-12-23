"""TEMPORARY diagnostic (2026-11-26): name the reader pinning the WAL.

Trigger in the live server with ``kill -USR1 <pid>``; the dump is appended to
``<data_root>/wal_probe.txt`` (override with ``BLM_WAL_PROBE_OUT``).

Why it exists: ``PRAGMA wal_checkpoint(passive)`` fully checkpoints when
nothing holds a read snapshot (``0|874|874``) but froze at a single frame
within ~20 s of a fresh server start while the log grew ~0.4 MB/s.  The pin
lives inside the server process, so only in-process introspection can name it.
This module enumerates every live ``sqlite3.Connection``, reports the ones
with an open transaction, and walks GC referrers back to the owning
object / frame / thread.

DELETE THIS FILE and the ``install()`` call in ``server.py`` once the reader
is fixed — it is a probe, never production logic.
"""

from __future__ import annotations

import gc
import os
import signal
import sqlite3
import sys
import threading
import traceback
import types
from datetime import datetime, timezone
from pathlib import Path

#: Referrer-tree depth per connection.  3 reaches ``conn -> frame -> instance``
#: and ``conn -> generator -> frame``; deeper is noise (the whole module graph).
_DEPTH = 3
#: Cap nodes printed per connection so one dump stays readable.
_NODE_CAP = 40
_locks = threading.Lock()


def _thread_frames() -> dict[int, tuple[str, int]]:
    """id(frame) -> (thread name, ident) for every frame on every live stack."""
    out: dict[int, tuple[str, int]] = {}
    for ident, top in sys._current_frames().items():
        t = threading._active.get(ident)
        name = getattr(t, "name", None) or f"tid-{ident}"
        frame = top
        while frame is not None:
            out[id(frame)] = (name, ident)
            frame = frame.f_back
    return out


def _short(s: str, n: int = 120) -> str:
    return s if len(s) <= n else s[: n - 3] + "..."


def _describe(obj, threads: dict[int, tuple[str, int]]) -> str:
    if isinstance(obj, sqlite3.Connection):
        return f"sqlite3.Connection(id={id(obj):x})"
    if isinstance(obj, sqlite3.Cursor):
        return f"sqlite3.Cursor(id={id(obj):x})"
    if isinstance(obj, types.FrameType):
        where = (f"{obj.f_code.co_filename}:{obj.f_lineno} "
                 f"in {obj.f_code.co_name}")
        th = threads.get(id(obj))
        return (f"frame {where} [thread {th[0]}]" if th
                else f"frame {where} [thread gone]")
    if isinstance(obj, types.GeneratorType):
        fr = obj.gi_frame
        where = (f"{obj.gi_code.co_filename}:"
                 f"{fr.f_lineno if fr else 0} in {obj.gi_code.co_name}")
        th = threads.get(id(fr)) if fr is not None else None
        return (f"generator {where} [thread {th[0]}]" if th
                else f"generator {where}")
    if isinstance(obj, dict):
        return f"dict(len={len(obj)})"
    if isinstance(obj, (list, tuple, set)):
        return f"{type(obj).__name__}(len={len(obj)})"
    t = type(obj)
    return f"{t.__module__}.{t.__qualname__}(id={id(obj):x})"


#: Skip frames belonging to this probe: they hold the connection in their
#: own locals and would otherwise report themselves as the "owner".
_SELF_FILE = os.path.abspath(__file__)


def _iter_stacks():
    """(tid, thread name, [frames newest-first]) for every live thread."""
    for ident, top in sys._current_frames().items():
        name = getattr(threading._active.get(ident), "name", None) \
            or f"tid-{ident}"
        frames = []
        fr = top
        while fr is not None:
            frames.append(fr)
            fr = fr.f_back
        yield ident, name, frames


def _container_hit(v, conn, local_name: str) -> str | None:
    """One-line description if ``v`` holds ``conn`` one level down, else None."""
    if isinstance(v, dict):
        if len(v) <= 2000:
            for k, vv in v.items():
                if vv is conn:
                    return f"dict '{local_name}'[{k!r}]"
        return None
    if isinstance(v, (list, tuple, set, frozenset)):
        if len(v) <= 2000:
            for i, vv in enumerate(v):
                if vv is conn:
                    return f"{type(v).__name__} '{local_name}'[{i}]"
        return None
    try:
        d = getattr(v, "__dict__", None)
    except Exception:
        return None
    if isinstance(d, dict) and len(d) <= 500:
        for ak, av in d.items():
            if av is conn:
                return f"attribute {type(v).__name__}.{ak} (via local '{local_name}')"
    return None


def _owner_lines(conn) -> list[str]:
    """Name the thread/frame/object holding ``conn``, by identity.

    CPython 3.12's ``gc.get_referrers`` does NOT report an executing frame
    that holds an object in its fast locals (verified 2026-11-26), so the
    stack locals are scanned directly — that is the reliable path for a
    connection parked in a sleeping thread.
    """
    out: list[str] = []
    for ident, name, frames in _iter_stacks():
        for fr in frames:
            if os.path.abspath(fr.f_code.co_filename) == _SELF_FILE:
                continue
            try:
                loc = fr.f_locals
            except Exception:
                continue
            for local_name, v in loc.items():
                hit = (f"local '{local_name}'" if v is conn
                       else _container_hit(v, conn, local_name))
                if hit:
                    out.append(f"  owner: thread {name} (tid {ident}) {hit} "
                               f"in {fr.f_code.co_name} "
                               f"({fr.f_code.co_filename}:{fr.f_lineno})")
    return out


def _referrer_lines(conn, threads) -> list[str]:
    """BFS over gc referrers, one indented line per node (secondary evidence:
    catches module-level / object-graph holders no live frame mentions)."""
    lines: list[str] = []
    seen = {id(conn)}
    frontier = [(conn, 0)]
    while frontier:
        node, depth = frontier.pop(0)
        if depth >= _DEPTH:
            continue
        try:
            refs = gc.get_referrers(node)
        except Exception:
            continue
        for ref in refs[: _NODE_CAP]:
            rid = id(ref)
            if rid in seen:
                continue
            seen.add(rid)
            lines.append("    " * (depth + 1) + "<- " + _describe(ref, threads))
            if len(lines) >= _NODE_CAP:
                return lines
            frontier.append((ref, depth + 1))
    return lines


def _pinned_threads(threads: dict[int, tuple[str, int]]) -> list[str]:
    """Stacks of threads currently INSIDE a sqlite3 call (a running statement
    holds a read snapshot for as long as it steps)."""
    out: list[str] = []
    for ident, name, frames in _iter_stacks():
        if any(os.path.abspath(f.f_code.co_filename) == _SELF_FILE
               for f in frames):
            continue
        if not any("sqlite3" in f.f_code.co_filename for f in frames[:4]):
            continue
        top = frames[0]
        out.append(f"-- thread {name} (tid {ident}) top="
                   f"{top.f_code.co_filename}:{top.f_lineno} "
                   f"in {top.f_code.co_name}")
        for fr in frames[:30]:
            out.append(f"     {fr.f_code.co_filename}:{fr.f_lineno} "
                       f"in {fr.f_code.co_name}")
    return out


def _db_sizes() -> list[str]:
    out: list[str] = []
    paths = os.environ.get("BLM_POKERBET_DB")
    for p in [paths] if paths else []:
        d = Path(p)
        for suffix in ("", "-wal", "-shm"):
            f = Path(str(d) + suffix)
            try:
                st = f.stat()
                out.append(f"  {f} {st.st_size} bytes "
                           f"mtime={datetime.fromtimestamp(st.st_mtime, timezone.utc).isoformat()}")
            except OSError:
                out.append(f"  {f} (absent)")
    return out


def _dump(out_path: Path) -> None:
    threads = _thread_frames()
    conns = [o for o in gc.get_objects()
             if isinstance(o, sqlite3.Connection)]
    open_txn = [c for c in conns
                if getattr(c, "in_transaction", False)]

    lines: list[str] = []
    lines.append("")
    lines.append("=" * 78)
    lines.append(f"BLM WAL PROBE {datetime.now(timezone.utc).isoformat()} "
                 f"pid={os.getpid()} "
                 f"thread={threading.current_thread().name}")
    lines.append(f"live sqlite3.Connection objects: {len(conns)}  "
                 f"with open transaction: {len(open_txn)}")
    lines.extend(_db_sizes())
    for i, c in enumerate(open_txn, 1):
        lines.append(f"-- [{i}] in_transaction=True "
                     f"sqlite3.Connection(id={id(c):x})")
        owners = _owner_lines(c)
        lines.extend(owners or ["  owner: NOT found in any live frame "
                               "(module-level or object-graph hold)"])
        lines.extend(_referrer_lines(c, threads))
    stacks = _pinned_threads(threads)
    if stacks:
        lines.append("-- threads currently inside sqlite3 / blm_v4:")
        lines.extend(stacks)
    else:
        lines.append("-- no thread currently inside sqlite3 / blm_v4")
    text = "\n".join(lines) + "\n"
    with _locks:
        with open(out_path, "a", encoding="utf-8") as fh:
            fh.write(text)
    sys.stderr.write(f"[wal_probe] dumped {len(conns)} connections, "
                     f"{len(open_txn)} in transaction -> {out_path}\n")


def _dump_guarded(out_path: Path) -> None:
    try:
        _dump(out_path)
    except Exception:
        try:
            with _locks, open(out_path, "a", encoding="utf-8") as fh:
                fh.write("\n[wal_probe] dump failed:\n")
                fh.write(traceback.format_exc())
        except Exception:
            pass


def install(data_root) -> Path | None:
    """Register SIGUSR1 -> async dump.  Returns the dump path, or None."""
    flag = os.environ.get("BLM_WAL_PROBE", "1").strip().lower()
    if flag in ("0", "false", "no", "off"):
        return None
    out_path = Path(os.environ.get("BLM_WAL_PROBE_OUT")
                    or (Path(data_root) / "wal_probe.txt"))

    def _on_signal(signum, frame):  # runs in the main thread's interpreter loop
        # Never do the walk in the handler: gc.get_objects() over this heap
        # takes seconds and would stall the event loop.  Hand off to a thread.
        threading.Thread(target=_dump_guarded, args=(out_path,),
                         name="wal-probe", daemon=True).start()

    try:
        signal.signal(signal.SIGUSR1, _on_signal)
    except (ValueError, OSError):
        return None
    return out_path
