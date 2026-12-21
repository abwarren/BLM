# BLM Migration Verification (Phase 7.3 / 7.7)

**Date:** 2026-12-21 SAST
**Source:** `/home/ubuntu/BLM` (laptop `portable-ubuntu`)
**Destination:** `blm-stage-cpt` (`i-0d6c4d01114f52bf4`), `/srv/blm/data`
**Verdict:** **data migration VERIFIED** (193/193 files, checksums and counts
reconciled). **Application migration and cutover are NOT done** — see §7.

---

## 1. Manifest reconciliation on EC2

Command (on EC2): `phase7_reconcile.py --manifest BLM_MIGRATION_MANIFEST.csv --root /srv/blm/data --out ec2_reconcile.json`

| Result | Value |
|---|---:|
| Manifest rows checked | 193 |
| Destinations present with exact size | **193 / 193** |
| SHA-256 matches for files <= 64 MiB | all compared OK |
| Bad rows | **0** |
| Manifest bytes reconciled | 84,498,781,809 (78.70 GiB) |

Summary by category: all 14 categories `ok == total`, `bad == 0`
(evidence: `docs/migration/evidence/ec2_reconcile.json`).

## 2. Checksum evidence

- **191 small files (1.68 GB):** SHA-256 computed on the source, uploaded to
  S3, restored to EC2 and checked with `sha256sum -c small.sha256` →
  **191 files OK** (`DONE small sync+verify: 191 files OK`).
- **`blm_metrics_clean.db` (16,700,657,664 bytes):** split into 16 × 1 GiB raw
  chunks; each chunk's SHA-256 was computed from the source stream, uploaded,
  re-computed on EC2 after decompression and compared before append →
  **16 / 16 chunks verified**; final size matches the manifest.
  Chunk hashes: `docs/migration/evidence/blm_metrics_clean.db.chunk_sha256.txt`.
- **`blm_pokerbet.db` (66,117,574,656 bytes):** same procedure with 62 chunks
  (61 × 1 GiB + 619,323,392 bytes) → **62 / 62 chunks verified**; final size
  matches the manifest.
  Chunk hashes: `docs/migration/evidence/blm_pokerbet.db.chunk_sha256.txt`.
- **Limit (stated honestly):** no single full-file SHA-256 was computed for the
  two large DBs. Their content identity is proven by the per-chunk SHA-256
  chain (source → S3 → EC2) and the exact final size. For those two rows the
  manifest `sha256` column is empty; chunk hashes are in `evidence/`.

## 3. Database integrity — EC2 (read-only, `mode=ro` + `query_only=1`)

| Destination database | Size (bytes) | `PRAGMA quick_check(3)` | Source | Result |
|---|---:|---|---|---|
| `live/blm_metrics_clean.db.live_analytics.db` | 12,460,032 | ok | ok | pass |
| `live/blm_betting.db` | 2,957,312 | ok | ok | pass |
| `live/blm_auth.db` | 540,672 | ok | ok | pass |
| `live/blm_historical.db` | 143,360 | ok | ok | pass |
| `history/blm.db` | 210,505,728 | ok | ok | pass |
| `history/blm_ts.db` | 590,487,552 | ok | ok | pass |
| `history/blm_v2.db` | 24,576 | ok | ok | pass |
| `rag/blm_context.db` | 77,672,448 | ok | ok | pass |
| `live/blm_metrics_clean.db` | 16,700,657,664 | **not page-walked** (see §4) | not page-walked | byte-identical copy |
| `quarantine/.../blm_pokerbet.db` | 66,117,574,656 | **not page-walked**; known torn | known torn | preserved in quarantine |

Backup databases checked on EC2:
- `backups/local/blm_pokerbet.pre-noedge-20260903T190202Z.db` → quick_check ok
- `backups/local/blm_pokerbet.pre-signal-noedge-20260903T191812Z.db` → quick_check ok
- `backups/local/db_trim_2026-09-20/blm_pokerbet.db` → original has a 1024-byte
  hot journal; quick_check on a **temporary copy** after SQLite rollback
  recovery → ok (0 tables). Original untouched.

Evidence: `docs/migration/evidence/local_verify.json`, `ec2_verify.json`.

## 4. Large-database integrity limitation

A full `PRAGMA quick_check` on the 16.7 GiB and 66 GiB databases was started on
EC2 and on the laptop. On the gp3 data volume it ran at about **3.5 MB/s**
(≈3,000 IOPS base limit on 4 KiB pages), so a full page walk would take hours
(estimated ~1 h for 16.7 GiB, several hours for 66 GiB). Both scans were stopped.

What was done instead for the two large files:
- byte identity with the source proven by per-chunk SHA-256 (16/16, 62/62);
- schema read on both sides: 7 tables (`blm_metrics_clean.db`) and 28 tables
  (`blm_pokerbet.db`) — equal;
- `page_count` read on both sides and equal: 4,077,309 and 16,141,986;
- `blm_pokerbet.db` is **torn** (`database disk image is malformed`) and is
  stored byte-for-byte in quarantine. It is **not** repaired and must not be
  used as an operational database.

The quarantined copy is byte-identical to the source; the source file was not
changed. A full integrity scan of these two files remains a follow-up (run it
when the volume throughput is raised, or from a copy on faster storage).

## 5. Record count reconciliation (source vs EC2)

All healthy databases smaller than 2 GiB were counted on both sides
(`phase7_verify.py`). **Every table count is equal.**

| Database | Table | Rows (source = EC2) |
|---|---|---:|
| `blm_metrics_clean.db.live_analytics.db` | competition_ledger | 74,619 |
| | pace_benchmark_cache | 19,180 |
| | historical_context_cache | 150 |
| `blm_betting.db` | bet_audit | 4,090 |
| | bet_candidates | 1,573 |
| | bet_executions | 1,758 |
| | betting_config | 20 |
| | cohort_perf | 17 |
| | betting_game_controls | 1 |
| `blm_auth.db` | auth_audit | 597 |
| | sessions | 505 |
| | users | 5 |
| `blm_historical.db` | 7 tables | all 0 |
| `blm.db` | snapshots | 614,180 |
| | games | 746 |
| | alerts | 0 |
| `blm_ts.db` | snapshots_v2 | 90,249 |
| | line_analysis | 90,112 |
| `blm_v2.db` | 2 tables | all 0 |
| `rag/blm_context.db` | chunks / chunks_fts | 21,404 |
| | files | 456 |
| | commits | 115 |
| | schemas | 53 |
| | meta | 1 |

For `blm_metrics_clean.db` and `blm_pokerbet.db` no full table scan was run
(storage limit, §4). Their row counts are covered by byte identity with the
source. Earlier source-side counts from the 2026-12-17..20 audits are for
reference only and are not a Phase 7 reconciliation: `blm_metrics_clean.db`
clean_games 87,872; `blm_pokerbet.db` games 74,598, snapshots 617,363,
market_observations 1,408,271, game_results 71,969.

## 6. Restore test (backup → restore demonstration)

The migration itself already demonstrated restore from the off-host copy:
1. All payload was uploaded to S3 (`migration-2026-12-21/`).
2. Restore script ran on EC2: small sync + `sha256sum -c` (191 OK), then chunked
   restore with per-chunk SHA-256 verification, final size check, and a
   resumable `.part` file.
3. Log evidence: `2026-12-21T02:53:17Z ALL DONE`, metrics 16/16, pokerbet 62/62.
4. A first restore attempt failed on a script bug (`PIPESTATUS` unbound), was
   fixed, the partial file was removed, and the full restore was re-run from
   scratch to the verified final state.

This shows the transfer/restore copy works. A full application-level backup and
restore drill (start API + collector from EC2 and restore from the EC2-local
backup path) is still part of cutover gates and was **not** performed.

## 7. What is NOT verified / not done

| Item | State |
|---|---|
| Application migration 7.4 (deploy repo from verified commit, env, venv, systemd, DB paths, Ollama) | **NOT DONE** — operator-gated; EC2 checkout is `wip/ledger-step1` `a57c0a8` (117 dirty entries), local is `fix/persistence-drop-window-2026-11-23`; reconciliation needed first |
| Cutover 7.5 (EC2 becomes primary; local services stopped; production services recreated) | **NOT DONE** — needs owner approval; local data untouched |
| Live collection / settlement verified on EC2 | not started (collector is disabled in `blm-stage.service`; live betting stays off) |
| Full quick_check for the two >2 GiB DBs | not run (storage speed); see §4 |
| `blm_pokerbet.db` repair/salvage | not requested; only preserved in quarantine |
| S3 staging payload deletion | not done; bucket still holds payload including `.env` object |

## 8. Definition-of-done against Phase 7.7

| Acceptance item | Status |
|---|---|
| 100 % of identified required files have verified destinations | **YES** — 193/193 |
| All healthy databases pass integrity checks | **PARTIAL** — all healthy DBs <= 2 GiB pass quick_check and counts match; two >2 GiB DBs not page-walked (byte-identical copies verified by SHA-256 chunks) |
| Corrupted databases preserved and quarantined | **YES** — torn `blm_pokerbet.db` byte-identical in `quarantine/` |
| Record counts and checksums reconcile where applicable | **YES** for checksums (191 file SHA-256 + 78 chunk SHA-256) and for 8 healthy DBs; large DB counts via byte identity |
| Services operate from EC2 | **NO** — application migration/cutover pending |
| Backup and restore demonstrated | **YES for migration payload** (S3 → EC2 restore verified); full service restore drill pending |
| Local source data remains available for rollback | **YES** — local untouched |
| Owner approves final cutover | **PENDING** |

**MIGRATION DATA: VERIFIED. MIGRATION COMPLETE: NO — cutover not done.**
