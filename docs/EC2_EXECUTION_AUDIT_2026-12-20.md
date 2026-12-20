# EC2 execution audit — 2026-12-20

**Directive:** `BLM — EC2 Autonomous Execution Directive` (priority HIGH).
**Workspace / repo path:** `/home/ubuntu/BLM` (the working checkout; no separate
`2424` directory exists on this host — see §2).
**Branch:** `fix/persistence-drop-window-2026-11-23`
**Base commit SHA:** `df8d491` ("Finalize v2 Git state in STATUS", 2026-12-18 09:10 +0200)
**Method:** read-only. No database writes, no service start/stop/restart, no
deletes, no Git history rewrite. Every number below was measured on this host
on 2026-12-20 between 04:55 and 05:30 SAST unless marked otherwise.

---

## 1. Headline result

**The execution environment is not the environment the directive assumes.**

The directive describes an EC2 instance with 16 vCPU and 32 GB RAM. The host
that actually holds this repository is a **bare-metal HP EliteBook 820 G2
laptop**:

| Item | Directive assumption | Measured reality |
|---|---|---|
| Provider / instance | AWS EC2 | none — `systemd-detect-virt` = `none`; no AWS metadata service response |
| vCPU | 16 | **4 logical** (2 cores × 2 threads), Intel i7-5600U @ 2.60 GHz |
| RAM | 32 GB | **15.5 GiB** total, 7.5 GiB available |
| Disk | not stated | 233 GB single device, **97.1% used, 6.7 GiB free** |
| GPU | not stated | **none usable** (Intel HD 5500; NVIDIA driver absent) |
| Production services | running | **blm-server and blm-collector unit files do not exist**; neither process is running |

Consequences for this session:

1. The 16-vCPU/32-GB target cannot be audited here — it does not exist.
   Provisioning was already recorded as blocked on AWS permissions
   (`docs/analysis/EC2_PROVISIONING_ATTEMPT_2026-12-17.md`).
2. "DeepSeek as independent reviewer" is unavailable in this environment
   (no API credential configured for it). Per Expert Plan §8A.3 every
   artefact produced here is **UNREVIEWED — NOT APPROVED**.
3. Heavy analytics, full-population reruns, model training, LoRA work and
   dataset copies are **prohibited** on this host: 6.7 GiB free, load average
   reached 16.9 during this audit, and measured disk write throughput is
   30 MB/s.

---

## 2. Repository recovery

| Check | Result |
|---|---|
| Working directory | `/home/ubuntu/BLM` |
| `2424` workspace | not found at `/2424`, `~/2424`, or as a directory under `/home/ubuntu`; the active checkout is `/home/ubuntu/BLM` |
| Remote | `origin git@github.com:abwarren/BLM.git` (fetch + push) |
| Branch | `fix/persistence-drop-window-2026-11-23`, up to date with `origin` at entry |
| HEAD | `df8d491` (2026-12-18 09:10:23 +0200) |
| Modified (not staged) | 17 files, incl. `AGENTS.md`, `blm_v4/api.py`, `blm_v4/collector.py`, `blm_v4/live_analytics/*`, `blm_v4/storage.py`, 5 test files |
| Untracked | prior-session analysis artefacts (e.g. `analysis/olv_vs_clv_by_league_2026-12-08.md`) plus earlier unreviewed peak-model draft files |
| Git diff size | 664 insertions / 57 deletions in the 17 modified files |

The uncommitted changes belong to earlier sessions or other agents. They were
**not** modified, staged or discarded by this session.

Documents read this session: `README.md`, `ROADMAP.md`, `AGENTS.md`,
`docs/BLM_EXPERT_PLAN.md`, `docs/BLM_CONTINUOUS_LEARNING_PROTOCOL.md`,
`docs/BLM_MILESTONE_REGISTER.md`, `STATUS.md` (head + tail),
`docs/analysis/REPO_RECOVERY_AND_REAUDIT_2026-12-17.md`.

**Continuation point found in `STATUS.md`:** continuous-learning cycle **C0002**
(peak / running-minimum v2 research) is in state `AWAITING_QA`. C0001 is also
`AWAITING_QA`. Milestones P0–P9 are all `NOT_STARTED` or `IN_PROGRESS`; none is
accepted. The recorded next actions are (a) independent QA of C0002 and (b) a
full-population rerun once storage/DB are safe. Neither is possible now:
DeepSeek is unavailable and storage is critical.

---

## 3. Infrastructure measurements

### CPU
- Model: Intel(R) Core(TM) i7-5600U CPU @ 2.60 GHz (Broadwell, 2015).
- 2 cores / 4 threads, 1 socket, x86_64.
- Load average at audit: **16.93 / 15.20 / 12.59** on 4 logical CPUs
  (≈4× oversubscribed). Credit: CPU utilisation is therefore near saturation
  from unrelated workloads (Chrome browser trees and other projects on the
  same box).

### Memory
- `MemTotal` 16 249 556 kB = **15.5 GiB**.
- `MemAvailable` ≈ 7.5 GiB during the audit.
- Swap: 12 GiB total (`/swapfile` 4 GiB + `/swapfile-blm` 8 GiB), 12 GiB free
  at audit time. No swap thrash observed at this moment.

### Storage
- Single device `/dev/sda` 238.5 GB, root filesystem `/dev/sda3` ext4:
  **215 GB used / 6.7 GB available / 97.1% — CRITICAL.**
- Inodes: 7% used (not a constraint).
- Measured write throughput: **30.0 MB/s** (`dd` 256 MiB, `oflag=direct`).
- A bounded `find` for files ≥2 GB in `/home/ubuntu` did **not complete within
  100 s** — the metadata scan is I/O-bound at this load. Large-file inventory
  is therefore incomplete.

Known space consumers (from direct `stat`, not `du`):

| File | Size |
|---|---|
| `blm_pokerbet.db` | 61.6 GiB |
| `blm_metrics_clean.db` | 15.6 GiB |
| `blm_ts.db` | 564 MB |
| `backups/` (whole tree) | 721 MB |
| `blm.db` | 201 MB |
| `blm_metrics_clean.db.live_analytics.db` | 12 MB |

The two main databases account for ≈77 GiB of 215 GiB used. The remaining
≈138 GiB was **not** attributed this session (scan too slow). This is an open
P1 item.

### GPU
- `nvidia-smi` fails (no driver). Only Intel HD Graphics 5500 present.
- Consequence: no CUDA inference, no LoRA/QLoRA fine-tuning on this host.

### OS and runtime
- Ubuntu 24.04.5 LTS, kernel 6.8.0-155-generic.
- Python 3.12.3, Node v18.19.1, Ollama installed and `active`
  (`/etc/systemd/system/ollama.service`, enabled).
- Chrome installed (used by the Playwright collector).

### Suitability verdict

| Workload | Supported here? |
|---|---|
| Collector + API (light, 20 s cadence) | Yes, if disk recovers — CPU/RAM are adequate |
| Read-only queries over indexed columns | Yes, with timeouts |
| Full-table scans on 61 GiB torn DB | No (I/O + torn pages) |
| Walk-forward training over the full population | No (CPU, RAM, disk headroom) |
| Local 7B specialist for routine assistance | **Measured unusable** (§5) |
| 16-vCPU/32-GB target workloads | No — the host does not exist |

---

## 4. Services, databases and data quality

### BLM services
- `systemctl list-unit-files 'blm*'` returns only `blm-lan-mgmt.service` (failed;
  unrelated router route task).
- `blm-server.service` and `blm-collector.service` **have no unit files**
  (`systemctl cat` → "No files found"), and no `blm_v4.collector` or
  `BLM/server.py` process is running (checked via `/proc` cmdlines).
- Dangling `multi-user.target.wants` entries for the removed BLM units still
  exist, which is why the box looks "configured" but serves nothing.
- No BLM timers are active (`blm-health-monitor`, `blm-wal-guard`,
  `blm-vacuum-rebuild`, `blm-overflow-*`, `blm-finals-refresh`).
- Port 2262 (BLM API) is not listening. The only web listeners belong to
  unrelated projects on this box.

**This contradicts `STATUS.md` entries that describe the collector as running.**
Those entries are stale (last collector activity below).

### Data freshness (read-only, max-rowid probe; deliberately avoids full scans)

| Series | Latest observation |
|---|---|
| `blm_pokerbet.db` → `snapshots` | **2026-12-18T09:42:39Z** (≈2 days stale) |
| `blm_metrics_clean.db` → `clean_observations` | **2026-12-19T22:16:52Z** (≈7 h stale at audit) |

`clean_observations` is newer than the collector's last snapshot. No process on
the host was writing at audit time. This inconsistency is **unexplained** and
must be investigated before the next data audit is trusted.

### Known database defects (carried forward, re-confirmed)
- `blm_pokerbet.db` is **torn**: column scans raise
  `database disk image is malformed` on `game_results` and `games.classification`.
  Prior-session counts stand: `games` 74 598; `snapshots` 617 363 (now
  640 294 rows by `COUNT(*)`), `market_observations` 1 408 271.
- `clean_games.final_total` is populated for only ~162 of ~87 800 games
  (settlement stalled). Peak/run-min labels avoid this dependency, but any
  settlement-based metric is on a tiny subset.
- No database was repaired this session (a 61 GiB rebuild needs ≥61 GiB free;
  only 6.7 GiB exists). **Repair is operator-gated and storage-gated.**

---

## 5. Local AI specialist (Qwen 7B via Ollama)

- Models present: `qwen2.5:7b` (4.7 GB, modified 2026-12-18), `qwen2.5:0.5b` (397 MB).
  The staging-only `blm-expert` model is not on this host.
- The repository has no BLM-specific system prompt or RAG index wired for the
  local model; `docs/rag/` holds the source corpus but no embedding index.
- **Measured benchmark on this host (2026-12-20, load avg ≈16):**

| Metric | Measured |
|---|---|
| Cold model load | 184.1 s |
| Prompt evaluation | 36 tokens in 23.55 s → **1.53 tokens/s** |
| Generation | 4 tokens in 5.07 s → **0.79 tokens/s** |
| Wall time for a 4-token answer | 214 s |

This is far too slow for research assistance. The earlier "7B works 24/7"
result was measured on the separate staging EC2 (`blm-stage-cpt`), not here.

**Decision:** the specialist layer stays `NOT_STARTED` (P7). No prompt,
fine-tune or RAG work is started on this host. It requires the target GPU or
multi-vCPU instance.

---

## 6. Work performed this session (repository changes)

| File | Change |
|---|---|
| `scripts/host_audit.py` | **new** — read-only host/service/DB freshness audit with `--json`; reuses `/proc` process detection so the audit cannot match itself; all DB access `mode=ro` + `PRAGMA query_only` |
| `tests/test_host_audit_2026_12_20.py` | **new** — 9 tests (parsers, disk thresholds, read-only DB probe, error paths, renderer) |
| `docs/EC2_EXECUTION_AUDIT_2026-12-20.md` | **new** — this document |
| `docs/BLM_MILESTONE_REGISTER.md` | appended P1 evidence entry (state unchanged) |
| `STATUS.md` | prepended this session's continuation point |

Commands executed (representative):
```
git status / git branch --show-current / git log --oneline -10 / git remote -v
lscpu; free -h; df -hT; lsblk; systemd-detect-virt; nvidia-smi; lsb_release -a
systemctl list-unit-files 'blm*'; systemctl cat blm-server blm-collector
ss -ltnp; journalctl -u blm-collector -n 5
dd if=/dev/zero of=/tmp/blm_io_test bs=1M count=256 oflag=direct
python3 scripts/host_audit.py
ollama run qwen2.5:7b --verbose "Reply with exactly: BLM_OK"
python3 -m pytest tests/test_host_audit_2026_12_20.py -q
```

**Tests:** `python3 -m pytest tests/test_host_audit_2026_12_20.py -q`
→ **9 passed in 2.29 s**. The full suite was **not** run: it needs ≈10 minutes,
the host is CPU/I/O saturated and storage is critical (AGENTS §5.3 baseline is
4 known pre-existing failures).

**Production impact:** none. No service was started, stopped or deployed; no
database was written; no production rule, stake limit or signal changed.
**Rollback:** delete the two new files (and the dated document) — nothing else
depends on them.

---

## 7. Blockers (in priority order)

1. **B1 — Storage critical.** 6.7 GiB free (97.1% used). Blocks DB repair,
   full-population research, dataset versioning and backups.
2. **B2 — Production pipeline down.** `blm-collector` and `blm-server` have no
   unit files and no running processes; data is 2 days stale. Restoring them is
   a production action and needs operator authorization (AGENTS §5.2).
3. **B3 — Torn `blm_pokerbet.db`.** Column scans on `game_results` /
   `games.classification` fail; repair needs free space.
4. **B4 — No EC2 16-vCPU host.** Provisioning blocked on AWS permissions
   (operator action). All compute-heavy phases are blocked behind it.
5. **B5 — Independent QA unavailable.** No DeepSeek credential in this
   environment → C0001, C0002 and this session's artefacts stay
   `AWAITING_QA`; no milestone can be accepted.
6. **B6 — Local 7B unusable** (0.79 tok/s generation). P7 blocked.
7. **B7 — Unexplained `clean_observations` freshness** newer than the last
   collector snapshot with no writer process.

---

## 8. Phased implementation checklist

Only tasks that are safe on this host are ticked. Everything else is blocked
with its reason.

### Phase 0 — Repository recovery and controls
- [x] Repository, branch, HEAD, upstream and working-tree state recorded (§1–2).
- [x] All governing documents located and read; missing/duplicate plan files noted.
- [x] Uncommitted and untracked work preserved, not staged.
- [ ] P0 accepted by independent QA — **blocked (B5)**.

### Phase 1 — Production safety and infrastructure
- [x] Fresh measured host, disk, GPU, memory and I/O audit (this document).
- [x] Read-only, repeatable audit tool with tests (`scripts/host_audit.py`).
- [x] Service inventory and data-freshness measurement; stale status corrected.
- [ ] Full large-file attribution for the ≈138 GiB unexplained usage — **next**.
- [ ] Free space recovery to a safe threshold (≥25 GiB) — **operator-gated**.
- [ ] Restore `blm-collector` / `blm-server` unit files and verify collection —
      **operator-gated (B2)**.
- [ ] Full database backup inventory + restore test — **blocked (B1)**.
- [ ] Provision 16-vCPU/32-GB Linux host, migration rehearsal, rollback —
      **blocked (B4)**.

### Phase 2 — Data integrity and canonical datasets
- [ ] Table inventory, count reconciliation, provenance audit — **blocked (B3)**.
- [ ] Repair/rebuild torn `blm_pokerbet.db` — **blocked (B1)**.
- [ ] Versioned dataset builder + quality report — **blocked (B1, B4)**.

### Phases 3–6
- Blocked by Phase 2 acceptance and B4/B5.

### Phase 7 — BLM Expert AI models
- [ ] Specialist benchmark — **measured unusable here (B6)**; needs target host.

### Phases 8–9
- Blocked by all earlier gates.

### Continuous learning
- C0001, C0002 remain `AWAITING_QA`; no promotion. Next safe research step is
  the H5 price-aware evaluation on the **existing bounded sample**, once
  storage headroom is restored.

---

## 9. Exact next action

1. Operator decision on B1/B2 (free space and service restoration) — the two
   blockers that make every other task unsafe.
2. Regardless of that decision, the next agent session should run
   `python3 scripts/host_audit.py --json` first, then attribute the ≈138 GiB of
   unattributed disk usage with a bounded, read-only scan, and record the
   result here as a new dated addendum (never edit this file's measurements).
