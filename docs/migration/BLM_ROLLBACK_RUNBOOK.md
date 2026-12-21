# BLM Rollback Runbook (Phase 7.5)

**Status:** cutover has **not** happened. The local laptop is still the
production host and its data is untouched. This runbook defines how to return
to the local environment if cutover is started and then fails.

---

## 1. Rollback principles

- Never delete local source data, local databases, backups or config while the
  rollback window is open.
- Never force-push or reset shared Git history.
- Never delete EC2 data or the S3 staging payload during a rollback; it is
  evidence and a second copy.
- Rollback does not require repair of the torn `blm_pokerbet.db`; the local
  environment has its own historical state as it was when frozen.
- Live betting must remain disabled on both sides during rollback.

---

## 2. Rollback triggers

Roll back to the local laptop if any of these occurs after cutover:

- API or collector fails to start on EC2 from the verified tree.
- Collector cannot write snapshots/clean observations ("torn DB", disk or I/O
  errors) and cannot be fixed quickly.
- Settlement stops updating `game_results` or writes are lost.
- Data freshness gap on EC2 exceeds the agreed threshold.
- Disk space or DB corruption appears on the EC2 data volume.
- Any safety gate is in doubt (stake limits, idempotency, kill switch,
  duplicate execution, unknown execution states).
- Owner requests rollback.

---

## 3. Rollback steps (if cutover was executed)

1. **Stop EC2 services:** `sudo systemctl stop blm-server blm-collector`
   (or the cutover unit names). Confirm no process holds the EC2 DBs.
2. **Leave EC2 data in place.** Do not delete or modify `/srv/blm/data`.
   Record the last EC2 snapshot timestamp and any rows written to EC2 live DBs.
3. **Re-enable the local laptop.** Start the existing local user units
   (`systemctl --user start blm-server blm-collector` or the operator's
   normal start procedure). Note the money gate: the local server drop-ins
   can arm live betting. Confirm `BETTING_DRY_RUN`, `BETTING_BROWSER_SUBMIT`,
   kill switch and auto-bet settings before starting, or start in dry-run.
4. **Confirm local data integrity:** check `/healthz`, `/api/v4/status`,
   fresh snapshots, and that local DB files have not been altered (sizes and
   timestamps should match the pre-cutover state recorded in `STATUS.md`).
5. **Point clients back to the local endpoint** (SSH tunnel as before).
6. **Reconcile divergence:** any rows written on EC2 after cutover are not on
   the laptop. Record them in `STATUS.md`; the operator decides whether to
   copy them back (read-only checks first) before resuming writes.
7. **Monitor** local collection/settlement until normal; update `STATUS.md`
   with the rollback result, timestamps and the EC2 state left behind.

## 4. Partial rollback

If only the API works and the collector fails, or vice versa: keep the working
part on EC2 only if it writes to the same DBs safely; otherwise stop both and
use the full rollback. Never run two collectors against two different copies of
the live DBs while betting is armed.

## 5. Rollback of the data migration only (no cutover)

If the EC2 copy is rejected before cutover:

- Stop using EC2 for BLM.
- Leave `/srv/blm/data` and the S3 bucket as-is (evidence) until the owner
  decides to delete them.
- Local laptop continues as before; nothing to restore on it.
- Note: the EC2 data copy is byte-identical to the local source (193/193
  files verified), so a re-migration later can reuse the S3 chunks or restart
  from the same manifest.

## 6. What is already reversible

- The migration wrote only to S3 and to EC2 `/srv/blm/data`.
- Nothing on the local laptop was modified or deleted.
- No local service was started or stopped.
- Git commits for Phase 7 documents/tooling can be reverted with a normal
  forward commit (no history rewrite).

## 7. Required record after rollback

Record in `STATUS.md`:
- rollback trigger and time (UTC);
- last EC2 write timestamp vs last local write timestamp;
- any data divergence between EC2 and local;
- services resulting state on both hosts;
- whether S3 staging and EC2 copy were retained.
