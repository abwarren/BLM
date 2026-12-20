# Operator-gated runbook — recreate `blm-collector.service` and `blm-server.service`

**Date:** 2026-12-20
**Status:** DRAFT. **No unit was started, stopped, enabled or reloaded to write
this file.** Every step below is for the operator.
**Parent:** `docs/EC2_EXECUTION_AUDIT_2026-12-20.md`
**Related:** `docs/analysis/EC2_RECLAIM_PLAN_2026-12-20.md`,
`docs/analysis/CLEAN_OBSERVATIONS_FRESHNESS_2026-12-20.md`

---

## 1. What the audit got right and what it missed

`EC2_EXECUTION_AUDIT_2026-12-20.md` recorded "no unit files" and "port 2262 not
listening". The port part is true. The unit part is only true for the **system**
manager.

**The units exist in the USER manager** of `ubuntu`:

| Unit | Fragment | State now |
|---|---|---|
| `blm-collector.service` | `/home/ubuntu/.config/systemd/user/blm-collector.service` | `disabled` |
| `blm-server.service` | `/home/ubuntu/.config/systemd/user/blm-server.service` | `disabled` |

Both are `WantedBy=default.target`, and `loginctl show-user ubuntu -p Linger`
reports `Linger=yes`, so user units do start at boot without a login session.

So this is **not** a missing unit problem. It is: units disabled, server not
listening, and the last collector run (2026-12-19 22:11–22:17Z) came from an
interactive shell, not from a unit (see the freshness report).

## 2. Canonical reconstruction source

**Do not install `deploy/blm-collector.service` or `deploy/blm-server.service`.**
They are stale copies of an older host and do not match this machine:

| Field | `deploy/` copy | Effective unit on this host |
|---|---|---|
| `User=` | `gdi` — **no such user** (`id gdi` fails) | none (user manager runs as `ubuntu`) |
| `WorkingDirectory` | `/home/gdi/BLM` — does not exist | `/home/ubuntu/BLM` (collector), `/home/ubuntu/blm-fix-price-mapping` (server) |
| `ExecStart` python | `/home/gdi/BLM/venv/bin/python` | `/usr/bin/python3` (3.12.3) |
| collector tick | `--tick 20` | `--tick 10` |
| `WatchdogSec` | absent | `240` (drop-in `99-watchdog-tolerance.conf`) |
| `MemoryMax` | absent | `3500M` collector, `2G` server |
| drop-ins | none | 5 (collector), 33 (server) |

`blm-dev/deploy/` holds the same stale `gdi` copies.

**The canonical source is the live drop-in set**, because the server unit's
drop-in `70-runtime-tree.conf` overrides `ExecStart` and `WorkingDirectory`,
and `80-betting-limits.conf` / `90-live-submit.conf` set the money limits.
Installing the repo copy would silently drop 30+ drop-ins, the betting limits
and the WAL preflight.

### Precondition: capture a manifest

Step S1 below captures the full effective config into the repository. Until
that manifest exists, "recreate from the repo" cannot be verified.

## 3. Preflight (read-only — safe to run now, no side effects)

| # | Check | Command | Expected on this host (measured 2026-12-20) |
|---|---|---|---|
| P1 | Unit fragments exist | `ls -1 ~/.config/systemd/user/blm-{collector,server}.service` | both listed — **PASS** |
| P2 | User linger on | `loginctl show-user ubuntu -p Linger` | `Linger=yes` — **PASS** |
| P3 | Python present | `/usr/bin/python3 -V` | `Python 3.12.3` — **PASS** |
| P4 | Collector imports | `cd /home/ubuntu/BLM && /usr/bin/python3 -c "import blm_v4.collector"` | no output — **PASS** |
| P5 | Server imports | `cd /home/ubuntu/blm-fix-price-mapping && /usr/bin/python3 -c "import server"` | no output — **PASS** |
| P6 | Port free | `ss -lntp \| grep :2262` | nothing — **PASS** |
| P7 | Free disk | `df -h / \| tail -1` | **FAIL** — 6.7 G free (97%) |
| P8 | DB readable (read-only) | `python3 -c` with `mode=ro` + `query_only` on `blm_pokerbet.db` | metadata ok, column scans raise *malformed* |
| P9 | WAL not oversized | `ls -l blm_pokerbet.db-wal blm_metrics_clean.db-wal` | both **0 bytes** — **PASS** |
| P10 | One collector only | `pgrep -af 'blm_v4.collector'` | empty — **PASS** |
| P11 | Kill switch value | read `betting_config` `auto_betting_enabled` | **`true`** (set 2026-11-24) — money path live on start |
| P12 | WAL preflight unit exists | `systemctl --user cat blm-wal-preflight.service` | exists (static) — **PASS** |
| P13 | Backup copy of DBs exists | `ls -l backups/backup_2026-12-20/` | `blm_betting.db`, `blm_auth.db` only |

**Gate G0:** P7 and P8 must pass before any unit starts. With 6.7 G free and a
torn 61.6 G database, a collector start writes into a database that cannot be
repaired afterwards. Clear blocker B1 first (reclaim plan, tier A).

## 4. Steps (operator only — STOP at each gate)

### S1 — capture the manifest (safe, no start)

```
mkdir -p deploy/units-2026-12-20
systemctl --user cat blm-collector.service blm-server.service \
  > deploy/units-2026-12-20/effective-units.txt
systemctl --user show blm-collector blm-server \
  -p ExecStart -p WorkingDirectory -p Environment -p Restart -p WatchdogSec \
  -p MemoryMax -p MemoryHigh -p FragmentPath -p DropInPaths \
  > deploy/units-2026-12-20/effective-properties.txt
cp -a ~/.config/systemd/user/blm-collector.service \
      ~/.config/systemd/user/blm-collector.service.d \
      ~/.config/systemd/user/blm-server.service \
      ~/.config/systemd/user/blm-server.service.d \
      deploy/units-2026-12-20/
```
This is the only way to hold a versioned copy of the real units. Commit it.

### S2 — back up the live units before any edit (safe)

```
cp -a ~/.config/systemd/user/blm-collector.service{,.bak-20261220}
cp -a ~/.config/systemd/user/blm-server.service{,.bak-20261220}
cp -a ~/.config/systemd/user/blm-collector.service.d{,.bak-20261220}
cp -a ~/.config/systemd/user/blm-server.service.d{,.bak-20261220}
```

### S3 — reload the manager (safe, does not start anything)

```
systemctl --user daemon-reload
systemctl --user show blm-collector -p ExecStart -p WorkingDirectory  # unchanged?
systemctl --user show blm-server   -p ExecStart -p WorkingDirectory  # unchanged?
```

### S4 — restore `enabled` state (safe, still does not start)

Both units are currently `disabled`. If they should return at boot:

```
systemctl --user enable blm-collector.service blm-server.service
```

`enable` does not start a unit. Verify with
`systemctl --user is-enabled blm-collector blm-server` → `enabled`.

**Gate G1 — monetary gate.** Before any start, decide the auto-bet state.
`blm-server` runs with `BETTING_DRY_RUN=false`, `BETTING_BROWSER_SUBMIT=true`,
`BETTING_MAX_STAKE_PER_BET=2000.00`, and the store says
`auto_betting_enabled=true`. Starting the server therefore arms live betting.
Recommended: set the kill switch OFF first, verify collection, then re-enable
under operator supervision. This is a production money decision — not an agent
decision.

### S5 — start the collector only (GATED)

```
systemctl --user start blm-collector.service
systemctl --user status blm-collector.service --no-pager
```

Expect `Type=notify` READY within ~60 s (`startup grace until +60s` appears in
the journal). Then run smoke tests SM1–SM5 before starting the server.

### S6 — start the server only after S5 passes (GATED)

```
systemctl --user start blm-server.service
systemctl --user status blm-server.service --no-pager
```

### S7 — confirm no duplicate pipeline

```
pgrep -af 'blm_v4.collector' | wc -l      # must be 1
pgrep -af 'server.py' | wc -l             # must be 1
```

The 2026-12-19 run was started by hand beside the units. Two collectors on one
database is a data-integrity fault, not a nuisance.

### S8 — enable the timers, one family at a time (GATED)

```
systemctl --user list-timers 'blm*' --all --no-pager   # all currently disabled
```
Enable only what is needed: `blm-health-monitor.timer`,
`blm-wal-guard.timer`, `blm-wal-fold.timer`, `blm-finals-refresh.timer`.
Do **not** enable `blm-vacuum-rebuild.timer` before the reclaim plan is done.

## 5. Smoke tests (read-only)

| # | Test | Command | Pass condition |
|---|---|---|---|
| SM1 | Process alive | `systemctl --user is-active blm-collector` | `active` |
| SM2 | Tick advancing | `python3 -m json.tool blm_v4/state/collector_state.json` | `last_tick_at` moves within 30 s; `tick` increments |
| SM3 | Snapshots rising | `collector_state.json` → `snapshots_total` | **increases** — this is the exact signal that failed on 2026-12-19 (`snapshots_total: 0`) |
| SM4 | No deferral storm | `journalctl --user -u blm-collector --since '10 min ago' \| grep -c 'deferred (torn DB)'` | 0 for a healthy DB; non-zero confirms B3 is still open |
| SM5 | Error counter flat | `collector_state.json` → `errors`, `consecutive_empty_ticks` | `errors` not rising |
| SM6 | Server listening | `curl -sf http://127.0.0.1:2262/healthz` | HTTP 200 |
| SM7 | Metrics DB advancing | read-only `max(captured_at)` on `clean_observations` | newer than the start time |
| SM8 | Betting gate as intended | `betting_config` `auto_betting_enabled` + one `/api/v4/betting/...` read | matches the G1 decision |
| SM9 | Single collector | `pgrep -af 'blm_v4.collector' \| wc -l` | `1` |

Run SM1–SM5 before SM6–SM8. A collector that starts but writes
`snapshots_total: 0` is the 2026-12-19 failure, not a success.

## 6. Rollback

| # | Situation | Action |
|---|---|---|
| R1 | Collector starts but `snapshots_total` stays 0 | `systemctl --user stop blm-collector` — the torn DB (B3) is the cause; do not restart in a loop |
| R2 | Unit misbehaves after an edit | `cp -a ~/.config/systemd/user/blm-collector.service.bak-20261220 ~/.config/systemd/user/blm-collector.service` then `daemon-reload` |
| R3 | Drop-in set broken | `rm -rf ~/.config/systemd/user/blm-server.service.d && cp -a ~/.config/systemd/user/blm-server.service.d.bak-20261220 ~/.config/systemd/user/blm-server.service.d` then `daemon-reload` |
| R4 | Started by mistake / wrong limits | `systemctl --user stop blm-server blm-collector`; unset auto-bet before any restart |
| R5 | Return to the exact pre-runbook state | `systemctl --user stop blm-collector blm-server; systemctl --user disable blm-collector blm-server` (both were `disabled` before) |

Rollback never touches a database. No rollback step deletes or rewrites a `.db`,
`.db-wal` or `.db-shm` file.

## 7. Risks

1. **Money on start.** `auto_betting_enabled=true` plus
   `BETTING_DRY_RUN=false` means a server start arms live betting. Gate G1 is
   the only control. It must be an operator decision.
2. **Torn database.** A collector start writes into a malformed 61.6 G
   database with 6.7 G free. P7/P8 gate this.
3. **Duplicate pipeline.** The failed 2026-12-19 start was manual. S7 must
   pass before timers are enabled.
4. **Servers from two trees.** The collector runs from `/home/ubuntu/BLM`; the
   server runs from `/home/ubuntu/blm-fix-price-mapping` (branch
   `fix/z-repeat-guard-2026-12-01`). The two are not the same code. This split
   is a pre-existing condition, recorded here, not fixed by this runbook.
5. **No system unit.** `systemctl status blm-server` (system manager) will
   always say "not found". Use `systemctl --user`.

## 8. Exact next action

Operator answers gate G0 (free space / torn DB) and gate G1 (auto-bet state).
Then S1 and S2 only — both are safe and create the versioned unit copies the
repository does not have.
