# BLM EC2 Storage Architecture (Phase 7.2)

**Date:** 2026-12-21 SAST
**Destination instance:** `i-0d6c4d01114f52bf4` (`blm-stage-cpt`), `af-south-1a`,
private IP `172.31.1.213`, t3.2xlarge (8 vCPU, 30 GiB RAM), Ubuntu 24.04.5 LTS,
kernel `7.0.0-1017-aws`. State: running.
**Status:** storage architecture in place; data restored and verified. This is
the **initial migration destination**, not yet the production cutover target.

---

## 1. Current storage facts (measured 2026-12-21)

| Item | Value |
|---|---|
| EBS volume | `vol-07e854ea322adb1a5`, 200 GiB, gp3, **encrypted**, attached `/dev/sda1` |
| Data partition | `/dev/nvme0n1p17`, 170 GiB ext4, mounted `/srv/blm/data` (`rw,noatime`) |
| Data filesystem use | 167 GiB total, **86 GiB used, 81 GiB free (52 %)** after restore |
| Root volume | `/dev/root`, 29 GiB, 22 GiB used, 6.1 GiB free (79 %) — **no datasets on root** |
| S3 staging | `s3://blm-overflow-243047261878-afsouth1/migration-2026-12-21/` (chunks, data, meta) |
| S3 access from EC2 | instance role `blm-stage-s3-role` (account `243047261878`) |

Root volume is not used for datasets. The application checkout
(`/home/ubuntu/blm`) and service units live on the root volume; all BLM data
lives on the encrypted data volume.

---

## 2. Capacity assessment (before transfer)

| Item | Size |
|---|---:|
| Total migration requirement (193 files) | **78.70 GiB** |
| — of which quarantined torn `blm_pokerbet.db` | 61.58 GiB |
| — of which live databases (`blm_metrics_clean.db` etc.) | 15.57 GiB |
| — all other data | 1.55 GiB |
| Free space on `/srv/blm/data` before restore | 155 GiB |
| Free space after restore | 81 GiB |

**Decision:** the existing `/srv/blm/data` partition is sufficient for the
initial migration (78.70 GiB used out of 155 GiB free; 81 GiB remains).
No extra EBS volume was required. If the data grows past ~130 GiB, add a
separate encrypted EBS volume and mount it under `/srv/blm/data` (for example
`/srv/blm/data/archive`) — do not grow the root volume and do not delete the
quarantine copy without owner approval.

---

## 3. Data separation on `/srv/blm/data`

| Concern | Path | Content |
|---|---|---|
| Live collection databases | `/srv/blm/data/live/` | `blm_metrics_clean.db`, `.live_analytics.db`, `blm_betting.db`, `blm_auth.db`, `blm_historical.db`, `-wal` |
| Historical databases | `/srv/blm/data/history/` | `blm.db`, `blm_ts.db`, `blm_v2.db` |
| Quarantine / recovery | `/srv/blm/data/quarantine/pokerbet-2026-12-21/` | byte-identical copy of torn `blm_pokerbet.db` + empty `-wal`; **not repaired** |
| Local backups | `/srv/blm/data/backups/local/` | 15 historical DB backups from the laptop |
| Model artefacts | `/srv/blm/data/models/` | `peak_runmin_v1/`, `peak_runmin_v2/`, datasets, concepts, directives |
| RAG / knowledge | `/srv/blm/data/rag/` | `blm_context.db`, scripts, README |
| Research artefacts | `/srv/blm/data/research/` | `analysis/`, `candidate_finals.json`, shadow files, tools |
| Monitoring | `/srv/blm/data/monitoring/` | `health/`, `prospective_health_history.jsonl` |
| Logs | `/srv/blm/data/logs/` | collector/service logs |
| Collector state | `/srv/blm/data/state/collector/` | state JSON files |
| Configuration (non-secret) | `/srv/blm/data/config/local-systemd/{user,deploy}/`, `config/config-backups/` | 72 local systemd units/drop-ins and config backups |
| Secret | `/srv/blm/data/config/blm.env` | local `.env`, mode `0600`, **never in Git** |
| Repository / application | `/home/ubuntu/blm/` (root volume) | Git checkout + `.venv` (not part of this data migration) |
| Ollama models | `/srv/blm/data/.ollama/`, `/home/ubuntu/ollama` (pre-existing) | `blm-expert`, `qwen2.5-coder:7b`, `qwen2.5:0.5b` |

The model tree is nested as `/srv/blm/data/models/models/...` because the source
directory `ml/` contains its own `models/` folder. The manifest mapping is kept
as-is so every path matches `BLM_MIGRATION_MANIFEST.csv`.

---

## 4. Pre-existing files on `/srv/blm/data` (untouched)

The instance already had an older staging tree from 2026-12-17 at the top of
`/srv/blm/data` (for example `blm.db`, `blm_auth.db`, `blm_betting.db`,
`blm_historical.db`, `blm_metrics_clean.db` 288 MB, `blm_pokerbet.db` 374 MB,
`blm_ts.db`, `derived/`, `blm_v4/`, `backups/`). Those files are **older,
smaller, pre-migration copies**. They were not modified or deleted. The
migrated payload lives in the category directories above.

**Important for cutover:** the running `blm-stage.service` still points
`BLM_POKERBET_DB=/srv/blm/data/blm_pokerbet.db` (the old top-level file) and
`BLM_DATA_ROOT=/srv/blm/data`. It is **not** reading the migrated set yet.
Cutover must re-point the environment to the new paths (see
`BLM_EC2_CUTOVER_RUNBOOK.md`).

---

## 5. Transfer paths

- **Small files (191 files, 1.68 GB):** staged locally, uploaded to
  `s3://.../migration-2026-12-21/data/`, SHA-256 list in `meta/small.sha256`,
  restored and verified with `sha256sum -c` on EC2 (191 OK).
- **Large files (2):** split into 1 GiB raw chunks, hashed from the source
  stream (SHA-256), compressed with zstd, uploaded to
  `s3://.../chunks/<rel>/`, restored chunk-by-chunk on EC2 with the same
  SHA-256 check before append, final size compared to the manifest.
  - `blm_metrics_clean.db`: 16 chunks, all verified.
  - `blm_pokerbet.db`: 62 chunks, all verified.
- **Secrets:** `.env` travels only inside the data payload and S3 object store;
  written `0600` on EC2; never logged and never committed to Git.
- **Restore behaviour:** the restore script is resumable: verified chunks
  already appended to `.part` are kept after a failure.

Tooling lives in `scripts/migration/` (`phase7_inventory.py`,
`phase7_transfer.sh`, `upload_small.sh`, `upload_large.sh`,
`ec2_restore.sh`, `phase7_verify.py`, `phase7_reconcile.py`).

---

## 6. Constraints and follow-ups

1. The quarantine copy is 61.58 GiB (78 % of the payload). Keep it until the
   owner decides on salvage/rebuild. Do not present it as a repaired DB.
2. gp3 base performance is ~3,000 IOPS; full SQLite page walks on the 16.7 GiB
   and 66 GiB databases are slow (measured ~3.5 MB/s). Integrity of the large
   files relies on chunk SHA-256 identity plus a schema/page-count read.
3. The S3 staging bucket still contains the full payload, including the `.env`
   object. It should be deleted (or lifecycle-expired) only after the owner
   approves cutover and confirmed the EC2 copy.
4. The EC2 Git checkout is on branch `wip/ledger-step1` (HEAD `a57c0a8`, with
   117 uncommitted entries), not the local branch. Application deployment from
   a verified commit is still open (see cutover runbook and the 2026-12-20
   local/EC2 reconciliation report).
