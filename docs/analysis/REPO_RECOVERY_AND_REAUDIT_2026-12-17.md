# Repo recovery and re-audit — 2026-12-17

**Purpose:** Phase 0 (repository recovery) + Phase 1 (production safety) evidence.
**Branch:** `fix/persistence-drop-window-2026-11-23`
**Method:** read-only (`mode=ro` + `PRAGMA query_only=ON`) against production DBs. No writes.

## 1. Host and disk

- Host: portable-ubuntu (production). Root fs `/dev/sdb3` 233 GB, 219 GB used, 2.7 GB free, 99%.
- Blocker: disk pressure. No expensive analytics, installs or intermediate datasets may run on this host. Rebuild/salvage and migration remain operator-gated.

## 2. Database inventory (read-only)

| Database | Size | Notes |
|---|---|---|
| blm_pokerbet.db | 60 GB | Torn tail; column scans fail with `database disk image is malformed`. |
| blm_metrics_clean.db | 16 GB | Count queries too slow on this disk (I/O bound); counts not re-measured this session. Prior audit: ~13.66M clean_observations, ~11.53M clean_projections. |
| blm_ts.db | 564 MB | not audited this session |
| blm.db | 201 MB | not audited this session |
| blm_betting.db | 2.9 MB | not audited this session |
| blm_auth.db | 532 KB | not audited this session |
| blm_historical.db | 140 KB | not audited this session |

## 3. Pokerbet row counts (read-only, 2026-12-17)

- `games`: 74,598 rows (status: ended 74,589 / live 21). `first_seen_at` min 2026-09-02T15:02:47Z, `last_seen_at` max 2026-12-17T15:41:40Z.
- `snapshots`: 617,363 rows. captured_at range 2026-11-29T02:50:44Z .. 2026-12-17T16:19:25Z.
- `market_observations`: 1,408,271 rows. captured_at range 2026-11-15T18:02:58Z .. 2026-12-17T16:15:06Z.
- `game_results`: 71,969 rows (count via rowid scan OK), but column scans raise `database disk image is malformed`. Result_at range, status counts and classification grouping NOT available until the salvage rebuild runs.
- `games` status and `games` classification grouping: classification column scan also raises the malformed error. Competition slugs readable via index-friendly grouping: betual-cba 8,983; betual-euroleague 17,188; betual-kbl 9,411; betual-nba 19,881; betual-tbsl 15,163; cyber-basketball-2k26-matches 3,535; plus small non-Betual slugs. Total 74,598.

## 4. Competition mapping audit (partial)

Betual covers 5 competitions (EuroLeague, NBA, TBSL, KBL, CBA) plus cyber-2k26. Classification isolation must be preserved: `BETUAL_NBA` spans all 5 Betual competitions and must be cut by `competition_slug`, never by `classification` alone (per AGENTS §5.4). Full reconciliation of `classification` column is blocked by the torn DB.

## 5. 7B model (EC2 staging, blm-stage-cpt)

- Ollama service: systemd unit `/etc/systemd/system/ollama.service`, `Restart=always`, `RestartSec=3`, `WantedBy=default.target`. Enabled and active.
- Models present: `blm-expert:latest` (4.7 GB), `qwen2.5-coder:7b` (4.7 GB), `qwen2.5:0.5b` (397 MB).
- Inference verified this session: `ollama run blm-expert "In one sentence, what is BLM?"` returned a correct one-sentence BLM description (~60 s CPU). Service restarts automatically.
- Disk on EC2: 29 GB total, 26 GB used, 2.1 GB free (93%). Headroom tight; monitor before large pulls.
- Conclusion: 7B works 24/7 on EC2 staging. Production host (portable-ubuntu) does not run Ollama; using the 7B from production would require either installing it there (disk insufficient) or calling the EC2 service over the network. This is an operator decision, not done this session.

## 6. Migration status

- AWS assumed role is S3-only (no EC2 management). Provisioning a 16-vCPU Linux instance is a manual AWS Console task for the operator (per prior audit doc). Not done.
- Migration runbook exists: `docs/analysis/MIGRATION_PREP_2026-12-17.md`.
- No service restarts, stops or deploys performed this session (AGENTS §5.2).

## 7. Plan adoption

- Adopted into `docs/`: `BLM_EXPERT_PLAN.md`, `BLM_MILESTONE_REGISTER.md`, `BLM_CONTINUOUS_LEARNING_PROTOCOL.md` (from GitHub main, 2026-12-17). These were absent from the local checkout.
- Milestones P0..P9 remain `NOT_STARTED` in the register; Phase 0 (repo recovery) is in progress. No milestone is marked complete.
- Independent QA (DeepSeek) is not available in this session; any artefact produced is UNREVIEWED — NOT APPROVED and stays AWAITING_QA.

## 8. Blockers

1. Disk full on production (99%) and staging (93%).
2. Torn `blm_pokerbet.db` prevents column scans on `game_results` and `games.classification`.
3. EC2 provisioning blocked on AWS permissions (operator action).
4. DeepSeek QA unavailable → no milestone can be accepted; dependent work stays BLOCKED_BY_DEPENDENCY.
