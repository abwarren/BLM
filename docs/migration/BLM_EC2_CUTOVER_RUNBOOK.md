# BLM EC2 Cutover Runbook (Phase 7.5)

**Status of this runbook: PLANNED — NOT EXECUTED.**
EC2 must become the primary BLM environment only after every gate below is
satisfied and the owner explicitly approves. Until then the local laptop
remains the production host and its data stays untouched.

---

## 0. Current position (2026-12-21)

| Prerequisite | State |
|---|---|
| Data inventory + manifest | done (`BLM_LOCAL_DATA_INVENTORY.md`) |
| Storage architecture | done (`BLM_EC2_STORAGE_ARCHITECTURE.md`) |
| Payload transferred + verified | done — 193/193 files, checksums and counts reconciled (`BLM_MIGRATION_VERIFICATION.md`) |
| Application deployed from verified commit on EC2 | **NOT DONE** — EC2 checkout is `wip/ledger-step1` (`a57c0a8`, 117 dirty entries); local is `fix/persistence-drop-window-2026-11-23` |
| `blm_pokerbet.db` usable for collection/settlement | **NO** — torn, quarantined; needs operator-approved salvage rebuild (B3) |
| Owner approval of cutover | **PENDING** |

Do not execute the cutover while any of these are open. Cutover with a torn
`blm_pokerbet.db` would start a collector that cannot persist snapshots or
settle results.

---

## 1. Gate checklist (all must be YES before cutover)

- [ ] Owner explicit approval for cutover (record date/time in `STATUS.md`).
- [ ] Application code: a single verified Git commit chosen for EC2; the
      local/EC2 branch divergence resolved per
      `docs/agent-reports/BLM_LOCAL_EC2_REPOSITORY_RECONCILIATION.md`.
- [ ] EC2 environment variables set to the migrated database paths (§3).
- [ ] Python venv rebuilt on EC2 from `requirements.txt`; tests run on EC2.
- [ ] `blm_pokerbet.db` healthy (repaired copy) or collection intentionally
      disabled with owner approval.
- [ ] Ollama + `blm-expert` verified on EC2 (already running on staging).
- [ ] systemd units recreated for the verified tree; logging/monitoring set up.
- [ ] EC2-local backup + restore drill passed.
- [ ] EC2 API and collector tested **independently** in dry-run mode.
- [ ] No live betting armed: `BETTING_DRY_RUN=true`,
      `BETTING_BROWSER_SUBMIT=false`, `auto_betting_enabled=false`,
      kill switch ON until the operator arms it deliberately.
- [ ] Rollback runbook reviewed and local data frozen at a known timestamp.

---

## 2. Application deployment (Phase 7.4) — to do

1. **Do not overwrite** `/home/ubuntu/blm` while it holds uncommitted work
   (117 entries). Fetch the verified commit into a new branch or a fresh
   directory (for example `/home/ubuntu/blm-prod`) using a Git bundle from
   the local repo, or resolve the reconciliation plan first.
2. Record the deployed commit hash in `STATUS.md`.
3. Create a fresh venv on EC2:
   `/home/ubuntu/blm-prod/.venv/bin/python -m venv .venv` + `pip install -r requirements.txt`.
4. Install only packages from the repository; never copy the laptop venv.
5. Never copy credentials, private keys or `.env` into Git. The `.env` payload
   already exists at `/srv/blm/data/config/blm.env` (mode `0600`).

---

## 3. Environment and database path mapping

Set in the service unit/drop-in or environment file (never in Git):

| Variable | Value on EC2 |
|---|---|
| `BLM_DATA_ROOT` | `/srv/blm/data` |
| metrics-clean DB | `/srv/blm/data/live/blm_metrics_clean.db` |
| live-analytics DB | `/srv/blm/data/live/blm_metrics_clean.db.live_analytics.db` |
| betting DB | `/srv/blm/data/live/blm_betting.db` |
| auth DB | `/srv/blm/data/live/blm_auth.db` |
| historical DB | `/srv/blm/data/live/blm_historical.db` |
| legacy history | `/srv/blm/data/history/blm.db`, `blm_ts.db`, `blm_v2.db` |
| RAG DB | `/srv/blm/data/rag/blm_context.db` |
| pokerbet DB | healthy repaired DB path only — **not** the quarantined torn copy |
| `BETTING_DRY_RUN` | `true` |
| `BETTING_BROWSER_SUBMIT` | `false` |
| `BLM_DISABLE_COLLECTOR` | `1` while testing the API only |

**Warning:** the existing `blm-stage.service` points
`BLM_POKERBET_DB=/srv/blm/data/blm_pokerbet.db` (the old 374 MB top-level
file, not the migrated set). Leaving that unit as-is would make the service
read stale data. Update it deliberately or create a new unit.

---

## 4. Services and configuration

1. Base the units on the migrated definitions under
   `/srv/blm/data/config/local-systemd/user/` and `.../deploy/`, but fix the
   known stale paths (`User=gdi`, `/home/gdi/BLM`, `/home/ubuntu/BLM`).
2. Keep server and collector as separate units. Enable `Restart=always`.
3. Keep data on `/srv/blm/data` (encrypted EBS). Never place datasets on the
   29 GiB root volume.
4. Configure monitoring: process up, `/healthz`, data freshness, disk free,
   collector tick. Set alerts before cutover.
5. Confirm Ollama points to the EC2 models (`blm-expert`).

---

## 5. Verification before switching traffic

Run independently and record output in `STATUS.md`:

1. **API only:** start server with collector disabled and dry-run on. Check
   `/healthz` 200, `/api/v4/status`, `/api/v4/live` (401 without auth = route
   alive), dashboard loads.
2. **Collector only:** start collector into the migrated live DB, verify new
   `snapshots`/`clean_observations` rows are written, no "torn DB" errors, no
   WAL growth anomalies.
3. **Settlement:** verify `game_results` updates on finished games (requires
   healthy pokerbet DB).
4. **Backup/restore drill:** create an EC2-local backup of the live DBs and
   restore it to a scratch path; run `PRAGMA quick_check` on the restored copy.
5. **Idempotency / safety gates:** confirm server-side stake limit (R2 000 per
   bet), daily limits, kill switch, dry-run and execution audit are active.
   Live betting stays off.

---

## 6. Switch-over steps (only after gates pass)

1. Snapshot/freeze local state: record last local snapshot timestamp; ensure no
   new writes land on local production (stop local collector/server or block
   access) **only at the moment of cutover**.
2. Start EC2 server + collector on the verified tree and migrated DBs.
3. Point clients/operator to the EC2 endpoint (port 2262 is bound to
   127.0.0.1 in `blm-stage.service` today; expose only via the existing
   SSH tunnel or an approved secure path — never open it publicly).
4. Monitor for 24–48 h: data freshness, DB errors, settlement, disk space,
   API errors.
5. Keep the local laptop and its complete data untouched during the rollback
   window (at least 7 days, owner decision).
6. After the window and owner approval: optionally disable (not delete) local
   units, remove the S3 staging payload
   (`s3://blm-overflow-243047261878-afsouth1/migration-2026-12-21/`, which
   contains the `.env` object), and schedule local backups.

---

## 7. Post-cutover actions (owner decision)

- Decide disposition of the 61.58 GiB quarantine copy (retain vs archive to
  S3 Glacier vs delete after salvage).
- Re-run full integrity checks on the large DBs when volume throughput allows.
- Schedule verified backups of `blm_metrics_clean.db` and future repaired
  `blm_pokerbet.db` off-instance.

**Do not declare migration complete until the owner accepts this cutover.**
