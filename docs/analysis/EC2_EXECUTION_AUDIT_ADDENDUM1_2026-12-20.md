# EC2 execution audit — addendum 1 (2026-12-20)

**Parent:** `docs/EC2_EXECUTION_AUDIT_2026-12-20.md`
**Branch:** `fix/persistence-drop-window-2026-11-23`
**Base commit at addendum:** `5a29975` (merge of the audit commit `89c6d8f`)
**Method:** read-only. No service change, no database write, no delete.

This addendum records two P1 findings that the parent audit left open.

---

## A1. Backup inventory — no restorable backup of production data

`AGENTS.md` §5.2 / Expert Plan Phase 1 require verified backups. Measured:

| Location | Content | Status |
|---|---|---|
| `backups/` (in repo) | 482 MB trim copy (2026-09-20) + Sep 2–3 pre-change copies | **stale**; newest full copy is ≤ 0.5 GB vs a 61.6 GiB source |
| `/home/ubuntu/blm-backups/landing-*` | code + test file snapshots, newest 2026-11-26 | **code only** — no database |
| `/home/ubuntu/blm-class-backup-20261126/` | `blm_betting.db` copies (2.4 MB) + code patch | **small DB only** |
| `/home/ubuntu/BLM_corrupt_backup/` | corrupt-DB copy | not a valid restore source |
| `/mnt/sda-archive` | empty, **not mounted** | backup target absent |
| `/mnt/blm-nvme` | empty, **not mounted** | backup target absent |

`/home/ubuntu/blm-backup-static.sh` and `blm-backup-to-sda.sh` write to
`/mnt/sda-archive` and `/mnt/blm-nvme`. Both directories exist but are empty
and unmounted, so those scripts cannot currently produce a backup.

**Finding:** the production databases (`blm_pokerbet.db` 61.6 GiB,
`blm_metrics_clean.db` 15.6 GiB) have **no recent restorable backup on this
host**. This is a P1 exit-criteria failure and an operator decision: either
re-attach the backup device or provision destination storage with ≥ 80 GiB free.

No backup of the two main databases was made this session: the root filesystem
has 6.7 GiB free, which cannot hold a copy of either main database.

**Backup performed and verified (05:29 SAST, small databases only):**
`sqlite3 "file:blm_betting.db?mode=ro" ".backup backups/backup_2026-12-20/blm_betting.db"`
and the same for `blm_auth.db`. Both copies pass `PRAGMA integrity_check`
(`ok`) and contain 10 and 4 tables respectively. The copies are under a
`.`-gitignored path (`*.db`), so no database is committed.

## A2. Disk attribution — partial

A bounded read-only scan (`find … -maxdepth 4 -type f -size +1G`) identified
105.8 GB of files ≥ 1 GB:

| Size | Path |
|---|---|
| 61.6 GB | `BLM/blm_pokerbet.db` |
| 15.6 GB | `BLM/blm_metrics_clean.db` |
| 10.0 GB | `windows-installer-source.iso` |
| 4.8 GB + 3.3 GB | `VirtualBox` (two trees) |
| 3.7 GB | `.hermes/state.db` |
| 2.7 GB | `ventoy-backup-ubuntu-26.04.iso` |
| 2.4 GB | `/var/lib/waydroid/images/system.img` |
| 1.7 GB | `MOSS-Transcribe-Diarize/…safetensors` |

≈ 109 GB of the 215 GB used remains unattributed. A deeper full-file scan
(`-size +100M`, all paths) was started at 05:18 and had **not completed after
20 minutes** at load average 16.9 and 30 MB/s disk — the scan itself is
I/O-starved. Result file (outside the repo): `/tmp/blm_disk_attribution_2026-12-20.txt`.

Observation for the next agent: the unattributed space is therefore spread
across many files below `/home/ubuntu` (other projects, virtualenvs, browser
profiles, logs) rather than one hidden large file, or sits inside
`/mnt/blm-overflow` (inactive mount unit). Verify before any deletion decision.

## A3. Confirmed safe next actions

1. Re-attach or provision backup storage; run a verified backup + restore test
   of `blm_betting.db` and `blm_auth.db` first (small, cheap, immediately useful).
2. Finish the disk attribution scan and record it here as a second addendum.
3. Operator decision on restoring `blm-collector` / `blm-server` units.
4. Do not delete any file listed above without owner authorization.
