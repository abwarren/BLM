#!/usr/bin/env python3
"""Backfill final totals for QUALIFYING-BET games from the authoritative feed.

WHY THIS EXISTS
---------------
The qualifying-bets panel grades every gate-cleared game against the final
total from `game_results`.  On 2026-11-22 the `blm_pokerbet.db` tail was torn
(`database disk image is malformed`); the settle/reconcile workers stopped and
`game_results` stopped receiving rows.  The qualifying games therefore have no
stored final, and the panel correctly renders "—" (it refuses to imply a result
it cannot prove).

The eu-swarm results feed is the SAME authority the results page uses
(see `blm_v4/swarm_results.py`): `get_result_games` with a date range returns
every basketball result with its exact `game_id` and full score line.  This
script reads the qualifying game ids from `blm_betting.db` (read-only), asks
the feed for each fixture day, and writes a small sidecar JSON so the API can
serve a PROVEN final without touching the torn database.

READ-ONLY: both source databases are opened `mode=ro` + `PRAGMA query_only=1`.
The only file written is the sidecar (default
`$BLM_DATA_ROOT/candidate_finals.json`), atomically.

Usage
-----
    python3 scripts/backfill_candidate_finals.py
    python3 scripts/backfill_candidate_finals.py --out /tmp/finals.json
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import sqlite3
import sys
import tempfile
from pathlib import Path

SITE_ID = 18751019
LANDING_URL = "https://www.pokerbet.co.za/en/sports/results"
USER_AGENT = ("Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36")
BASKETBALL_SPORT_ID = 3

# "121:107(40:31, 17:25, ...)" — the feed's compact score line.
_RE_SCORE = re.compile(r"^\s*(\d{1,3})\s*:\s*(\d{1,3})")

BULK_JS = r"""
async (arg) => {
  const {siteId, days, sportId} = arg;
  const out = {sid: null, days: {}, errors: []};
  const wait = {};
  const ws = new WebSocket('wss://eu-swarm-newm.pokerbet.co.za/');
  let sessionResolve, sessionReject;
  const sessionP = new Promise((res, rej) => {
    sessionResolve = res; sessionReject = rej;
  });
  ws.onopen = () => ws.send(JSON.stringify({
    command: 'request_session',
    params: {language: 'eng', site_id: siteId},
    rid: 'sess'}));
  ws.onerror = () => sessionReject(new Error('ws error'));
  setTimeout(() => sessionReject(new Error('session timeout')), 20000);
  ws.onmessage = (ev) => {
    let m;
    try { m = JSON.parse(ev.data); } catch (e) { return; }
    if (m.rid === 'sess') {
      out.sid = (m.data && m.data.sid) || null;
      sessionResolve(); return;
    }
    if (m.rid && wait[m.rid] !== undefined) {
      out.days[wait[m.rid]] = m;
      wait[m.rid] = null;
    }
  };
  try { await sessionP; } catch (e) {
    out.errors.push(String(e)); return out;
  }
  if (!out.sid) { out.errors.push('no sid'); return out; }
  for (const d of days) {
    const rid = 'd' + d.day;
    wait[rid] = d.day;
    ws.send(JSON.stringify({
      command: 'get_result_games',
      params: {is_date_ts: 1, from_date: d.from, to_date: d.to,
               live: 0, sport_id: sportId},
      rid}));
  }
  const deadline = Date.now() + 90000;
  while (Date.now() < deadline) {
    if (Object.values(wait).every(v => v === null)) break;
    await new Promise(r => setTimeout(r, 250));
  }
  try { ws.close(); } catch (e) {}
  return out;
}
"""


def _utc_day(value: str) -> str:
    return value[:10]


def _day_bounds(day: str) -> tuple[int, int]:
    d = dt.datetime.strptime(day, "%Y-%m-%d").replace(tzinfo=dt.timezone.utc)
    start = int(d.timestamp())
    return start, start + 86399


def _load_wanted(betting_db: Path) -> tuple[set[str], list[str]]:
    conn = sqlite3.connect(f"file:{betting_db}?mode=ro", uri=True, timeout=30)
    try:
        conn.execute("PRAGMA query_only=1")
        rows = list(conn.execute(
            "SELECT DISTINCT game_id, substr(at_utc, 1, 10) FROM bet_candidates"))
    finally:
        conn.close()
    ids = {str(r[0]) for r in rows if r[0]}
    days = sorted({_utc_day(r[1]) for r in rows if r[1]})
    return ids, days


def _parse_final(scores: str | None) -> tuple[int, int] | None:
    m = _RE_SCORE.match(scores or "")
    if not m:
        return None
    return int(m.group(1)), int(m.group(2))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--betting-db", default=os.environ.get(
        "BLM_BETTING_DB", "/home/ubuntu/BLM/blm_betting.db"))
    ap.add_argument("--out", default=os.environ.get(
        "BLM_CANDIDATE_FINALS_JSON",
        str(Path(os.environ.get("BLM_DATA_ROOT", "/home/ubuntu/BLM"))
            / "candidate_finals.json")))
    args = ap.parse_args()

    wanted, days = _load_wanted(Path(args.betting_db))
    if not wanted:
        print("no qualifying games — nothing to do")
        return 0
    # A fixture's result date can sit one day either side of the UTC day its
    # qualifying candidate was recorded, so pad the range.
    first = dt.datetime.strptime(days[0], "%Y-%m-%d") - dt.timedelta(days=1)
    last = dt.datetime.strptime(days[-1], "%Y-%m-%d") + dt.timedelta(days=1)
    ranges = []
    day = first
    while day <= last:
        frm, to = _day_bounds(day.strftime("%Y-%m-%d"))
        ranges.append({"day": day.strftime("%Y-%m-%d"), "from": frm, "to": to})
        day += dt.timedelta(days=1)
    print(f"qualifying games: {len(wanted)}  fixture days: {len(days)}  "
          f"querying {len(ranges)} day(s)")

    # Each day's bulk is a large frame; requesting all 31 days on one socket
    # silently dropped a whole day on 2026-12-05 (11-19: 1,534 results arrived
    # when asked alone, none in the 31-day batch).  Ask in small chunks and
    # retry a day whose frame never arrived.
    finals: dict[str, dict] = {}
    seen_days = 0
    from playwright.sync_api import sync_playwright

    def _absorb(days_payload: dict) -> None:
        nonlocal seen_days
        for day, message in (days_payload or {}).items():
            games = (((message or {}).get("data") or {}).get("games") or {}) \
                .get("game") or []
            if games:
                seen_days += 1
            for g in games:
                gid = str(g.get("game_id") or "")
                if gid not in wanted or gid in finals:
                    continue
                parsed = _parse_final(g.get("scores"))
                if parsed is None:
                    continue
                home, away = parsed
                finals[gid] = {
                    "final_home": home,
                    "final_away": away,
                    "final_total": home + away,
                    "scores": g.get("scores"),
                    "competition": g.get("competition_name"),
                    "team1": g.get("team1_name"),
                    "team2": g.get("team2_name"),
                    "fixture_date": day,
                    "source": "eu-swarm results feed (get_result_games)",
                }

    with sync_playwright() as pw:
        browser = pw.chromium.launch(
            headless=True,
            args=["--no-sandbox", "--disable-gpu", "--disable-dev-shm-usage"])
        ctx = browser.new_context(user_agent=USER_AGENT, locale="en-ZA")
        page = ctx.new_page()
        page.goto(LANDING_URL, timeout=45_000, wait_until="domcontentloaded")
        page.wait_for_timeout(6000)
        pending = list(ranges)
        for _attempt in range(2):
            still = []
            for i in range(0, len(pending), 4):
                chunk = pending[i:i + 4]
                res = page.evaluate(BULK_JS, {
                    "siteId": SITE_ID, "days": chunk,
                    "sportId": BASKETBALL_SPORT_ID})
                if res.get("errors"):
                    print("feed errors:", res["errors"], file=sys.stderr)
                days_payload = res.get("days") or {}
                _absorb(days_payload)
                still.extend(d for d in chunk if d["day"] not in days_payload)
            pending = still
            if not pending:
                break
            print(f"retrying {len(pending)} unanswered day(s): "
                  + ", ".join(d["day"] for d in pending))
        ctx.close()
        browser.close()

    missing = sorted(wanted - finals.keys())
    payload = {
        "generated_at": dt.datetime.now(dt.timezone.utc)
        .strftime("%Y-%m-%dT%H:%M:%SZ"),
        "source": "eu-swarm results feed (get_result_games, sport_id=3)",
        "query_days": [r["day"] for r in ranges],
        "days_with_results": seen_days,
        "wanted": len(wanted),
        "matched": len(finals),
        "missing": missing,
        "finals": finals,
    }
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(out.parent), prefix=".finals-")
    try:
        with os.fdopen(fd, "w") as fh:
            json.dump(payload, fh, indent=1, sort_keys=True)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, out)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)
    print(f"matched {len(finals)}/{len(wanted)} games  ->  {out}")
    if missing:
        print(f"missing {len(missing)}: {', '.join(missing[:20])}"
              f"{' ...' if len(missing) > 20 else ''}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
