# BLM Local Data Inventory (Phase 7.1)

**Date:** 2026-12-21 SAST
**Source host:** `portable-ubuntu` (HP EliteBook 820 G2, 4 logical CPUs, 15 GiB RAM,
USB-attached 238.5 GiB SSD, root `/dev/sda3` 83 % used)
**Source tree:** `/home/ubuntu/BLM` (79 GiB), repo branch
`fix/persistence-drop-window-2026-11-23`.
**Method:** read-only. Production databases were opened with `mode=ro` and
`PRAGMA query_only=1`. Nothing on the source was changed, moved or deleted.
**Tooling:** `scripts/migration/phase7_inventory.py`.
**Artifacts:**
- `docs/migration/BLM_MIGRATION_MANIFEST.csv` — one row per migrated file (193 rows).
- `docs/migration/BLM_NOT_MIGRATED.csv` — files deliberately left on the laptop.

---

## 1. Migration set — totals

| Metric | Value |
|---|---:|
| Files in manifest | 193 |
| Total size | 84,498,781,809 bytes = **78.70 GiB** |
| Files < 2 GiB (rsync/S3 verified by SHA-256) | 191 |
| Files >= 2 GiB (chunked, SHA-256 per 1 GiB chunk) | 2 |

### By category

| category | files | bytes | GiB |
|---|---:|---:|---:|
| quarantine_database | 1 | 66,117,574,656 | 61.577 |
| live_database | 5 | 16,716,759,040 | 15.569 |
| historical_database | 3 | 801,017,856 | 0.746 |
| backup | 15 | 759,825,408 | 0.708 |
| rag | 5 | 77,703,156 | 0.072 |
| research_artefact | 41 | 16,622,757 | 0.015 |
| monitoring | 4 | 6,975,091 | 0.006 |
| collector_state | 6 | 1,890,354 | 0.002 |
| logs | 9 | 247,704 | 0.000 |
| model_artefact | 26 | 105,031 | 0.000 |
| service_config | 72 | 52,464 | 0.000 |
| config_backup | 3 | 7,919 | 0.000 |
| config_secret | 1 | 373 | 0.000 |
| wal | 2 | 0 | 0.000 |

---

## 2. Databases (timestamps UTC; integrity from the read-only inventory)

| Source | Size (bytes) | mtime (UTC) | Integrity (inventory) | Destination on EC2 |
|---|---:|---|---|---|
| `blm_metrics_clean.db` | 16,700,657,664 | 2026-12-19T22:16:52Z | healthy (full check after transfer — see verification) | `/srv/blm/data/live/blm_metrics_clean.db` |
| `blm_metrics_clean.db-wal` | 0 | 2026-12-19T22:22:24Z | empty WAL | `/srv/blm/data/live/blm_metrics_clean.db-wal` |
| `blm_metrics_clean.db.live_analytics.db` | 12,460,032 | 2026-12-18T09:33:27Z | ok | `/srv/blm/data/live/blm_metrics_clean.db.live_analytics.db` |
| `blm_betting.db` | 2,957,312 | 2026-12-15T07:09:31Z | ok | `/srv/blm/data/live/blm_betting.db` |
| `blm_auth.db` | 540,672 | 2026-12-18T05:36:03Z | ok | `/srv/blm/data/live/blm_auth.db` |
| `blm_historical.db` | 143,360 | 2026-09-09T18:05:22Z | ok (empty tables) | `/srv/blm/data/live/blm_historical.db` |
| `blm_pokerbet.db` | 66,117,574,656 | 2026-12-19T22:17:00Z | **TORN** (`database disk image is malformed`) | `/srv/blm/data/quarantine/pokerbet-2026-12-21/blm_pokerbet.db` |
| `blm_pokerbet.db-wal` | 0 | 2026-12-19T22:19:39Z | empty WAL | `/srv/blm/data/quarantine/pokerbet-2026-12-21/blm_pokerbet.db-wal` |
| `blm.db` | 210,505,728 | 2026-09-29T18:42:30Z | ok | `/srv/blm/data/history/blm.db` |
| `blm_ts.db` | 590,487,552 | 2026-09-29T18:42:30Z | ok | `/srv/blm/data/history/blm_ts.db` |
| `blm_v2.db` | 24,576 | 2026-09-09T18:05:22Z | ok (empty tables) | `/srv/blm/data/history/blm_v2.db` |
| `rag/blm_context.db` | 77,672,448 | 2026-09-26T02:19:42Z | ok | `/srv/blm/data/rag/blm_context.db` |
| `blm_betting.db.bak-orphanfix-20261102T030342Z` | 1,183,744 | 2026-11-02T02:14:58Z | sha256 recorded | `/srv/blm/data/backups/local/...` |

Notes:
- `blm_pokerbet.db` is **preserved byte-for-byte in quarantine**. It is **not**
  repaired and must not be described as healthy. The original local file is
  left in place.
- No writer process was active on the laptop during the snapshot (`blm-server`
  and `blm-collector` user units are inactive). `-wal` files are 0 bytes.
- `-shm` files exist on the source; they are transient SQLite shared-memory
  sidecars and are deliberately not migrated (SQLite rebuilds them on open).
- WAL files are transferred only beside the same database snapshot and only
  when 0 bytes (no un-checkpointed data).

---

## 3. Other migrated trees

| Source | Category | Destination base | Notes |
|---|---|---|---|
| `backups/` (15 files, 0.71 GiB) | backup | `/srv/blm/data/backups/local/` | Historical DB backups from Sep–Dec 2026 |
| `rag/` (5 files, 77.7 MB) | rag | `/srv/blm/data/rag/` | Context DB + build/query scripts |
| `ml/` (26 files) | model_artefact | `/srv/blm/data/models/` | `peak_runmin_v1/v2`, datasets, fingerprints, model cards; nested `models/models/` kept as mapped |
| `analysis/` (41 files) | research_artefact | `/srv/blm/data/research/analysis/` | Research outputs and dated analyses |
| `health/` (4 files) | monitoring | `/srv/blm/data/monitoring/health/` | |
| `logs/` (9 files) | logs | `/srv/blm/data/logs/` | |
| `blm_v4/state/` (6 files) | collector_state | `/srv/blm/data/state/collector/` | Collector state JSON |
| `deploy/` (4 files) | service_config | `/srv/blm/data/config/local-systemd/deploy/` | Local service definitions (stale — see design notes) |
| `~/.config/systemd/user/blm-*` (68 files) | service_config | `/srv/blm/data/config/local-systemd/user/` | Effective local user units and drop-ins |
| `config-backups/` (3 files) | config_backup | `/srv/blm/data/config/config-backups/` | |
| `blm-overflow/` | tooling | `/srv/blm/data/research/tools/blm-overflow/` | |
| `.env` | config_secret | `/srv/blm/data/config/blm.env` | Contains secrets; NOT in Git; written `0600` on EC2 |
| `candidate_finals.json`, `prospective_health_history.jsonl`, `shadow_*.json(l)` | research/monitoring | `/srv/blm/data/research/` and `/srv/blm/data/monitoring/` | Sidecars |

---

## 4. Duplicates, obsolete, corrupt, quarantined, not migrated

Full list with reasons: `docs/migration/BLM_NOT_MIGRATED.csv`.

| Item | Classification | Reason |
|---|---|---|
| `blm_metrics.db` (0 bytes) | obsolete | Empty placeholder, not a database |
| `*.db-shm` (8 files) | transient | SQLite shared-memory sidecar; rebuilt on open |
| `test_env/*` | test fixture | Test databases, not production data |
| `blm.db?mode=ro&immutable=1` and similar | stray | Filesystem artifacts from a misquoted SQLite URI |
| `venv/`, `__pycache__/` | rebuildable | Rebuilt on EC2 |
| `betslip_dump.html` (62 MB) | debug artifact | Obsolete debug dump |
| `/home/ubuntu/BLM_corrupt_backup` (944 MB) | corrupt backup | Historical corrupt-DB backup; kept local |
| `/home/ubuntu/BLM-*` (test checkouts) | obsolete checkout | Code is in Git; kept local |
| `/home/ubuntu/blm-*` (old working trees, landing, etc.) | obsolete checkout | Code is in Git; kept local |
| `/home/ubuntu/blm_mail_extraction` (457 MB) | unrelated | Mail extraction output, not BLM data |
| `/home/ubuntu/blm-migration-2026-12-21/` | migration working dir | Logs, hashes, state; evidence only, not operational data |

**Duplicates:** the source has many historical duplicate working trees
(`blm-*`, `BLM-*`) and duplicate backups of the same databases. They are code /
history copies; the canonical operational set is the manifest above. The one
corrupt operational database is `blm_pokerbet.db`; it is preserved and
quarantined, never represented as repaired.

---

## 5. Files left on the source

Everything in the source tree stays in place. No local database, backup,
configuration or recovery file was deleted or modified during Phase 7.1–7.3.
