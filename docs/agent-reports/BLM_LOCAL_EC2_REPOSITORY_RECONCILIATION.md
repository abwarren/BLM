# BLM Local and EC2 Repository Reconciliation

**Date:** 2026-12-20
**Purpose:** Audit the local and EC2 repositories, protect all work, and define a safe
reconciliation plan. **No merge, deployment, reset, clean, or force-push was performed.**
**Status:** Audit and plan only. Awaiting operator approval before any reconciliation.

## 1. Current state

### 1.1 Local repository

| Item | Value |
|---|---|
| Path | `/home/ubuntu/BLM` |
| Branch | `fix/persistence-drop-window-2026-11-23` |
| HEAD | `268636a3f751f284a62c4a42140fed7b105ed671` |
| Remote | `git@github.com:abwarren/BLM.git` |
| Uncommitted entries | 87 (17 modified tracked files, 70 untracked files) |
| Working tree | Not clean. Contains Peak/Running-Minimum research, draft models, and other local work. |

### 1.2 EC2 repository

| Item | Value |
|---|---|
| Path | `/home/ubuntu/blm` |
| Branch | `wip/ledger-step1` |
| HEAD | `a57c0a84d100f3067d42cc02415889d3276501b6` |
| Remote | `git@github.com:abwarren/BLM.git` |
| Uncommitted entries | 117 (56 modified, 15 deleted, 46 untracked) |
| Working tree | Not clean. Contains substantial ledger, betting, analytics, tests, docs, and RAG work. |

### 1.3 Running service

- Service name: `blm-stage.service`.
- Status: active and enabled.
- Type: dashboard/API only.
- Collector: disabled (`BLM_DISABLE_COLLECTOR=1`).
- Betting submit: disabled (`BETTING_DRY_RUN=true`, `BETTING_BROWSER_SUBMIT=false`).
- Working directory: `/home/ubuntu/blm`.
- Start command: `/home/ubuntu/blm/.venv/bin/python server.py`.
- Data root: `/srv/blm/data`.
- Main pokerbet database: `/srv/blm/data/blm_pokerbet.db`.
- Restart policy: `Restart=always`, `RestartSec=5`.

The running service uses the EC2 repository working tree, not the local repository.

## 2. Commit history and common ancestry

### 2.1 EC2 HEAD history (newest first)

1. `a57c0a8` Cap a ledger page at 200 rows so the payload budget cannot be exceeded
2. `4f9e723` Halve the ledger's per-game trigger cost on real data
3. `c1fd6d4` Add the merged ledger read endpoint and its one page
4. `196aaa5` Refuse alerts built on an impossible score, and stop hiding a final's provenance
5. `64ef27f` Baseline the suite's known failures so a run means "nothing new is broken"
6. `2b4ab8f` Probe the account before the claim, and stop blind blocks burning the checkpoint
7. `a2100f5` Run every poller on one PeriodicWorker loop, and drop the copied helpers
8. `23efc65` WIP: snapshot of the running production server tree (2026-11-23 00:40 SAST)
9. `06cd95d` Cache the outcome block: a settled game is scanned once, not every poll
10. `9d30c53` Ship the outcome helpers the panel calls, and cache settled finals
11. `6a6f3ad` Panel: SUBMITTED is UNCONFIRMED, never PLACED
12. `bb5e432` Make the qualifying-bets ledger immutable and place-truthful
13. `57cd257` List qualifying bets per fixture and while Auto-Bet is off
14. `e896e4f` Feed the fast lane the game's real Q3 segment
15. `b6067d2` Add read-only DB Explorer analytics

### 2.2 Merge-base findings

| Comparison | Result |
|---|---|
| EC2 HEAD vs `origin/main` | Merge-base `03b242eafdd4b6af65f25a4ae2eed89b2b942dcb` |
| Local HEAD vs `origin/main` | Merge-base `03b242eafdd4b6af65f25a4ae2eed89b2b942dcb` |
| EC2 HEAD vs `origin/wip/prod-tree-2026-11-23` | Merge-base `23efc65ae050e418c1bb8cd86d532fc1a442736f` |
| EC2 HEAD contains `origin/wip/prod-tree-2026-11-23`? | Yes |
| EC2 HEAD contains `origin/main`? | Yes |
| EC2 HEAD contains `origin/wip/collector-tree-2026-11-23`? | No |
| Local HEAD contains `origin/wip/prod-tree-2026-11-23`? | No |
| `origin/wip/prod-tree-2026-11-23` contains local HEAD? | No |

Best available evidence: both local and EC2 share `03b242eafdd4b6af65f25a4ae2eed89b2b942dcb`
as a common ancestor with `origin/main`. EC2 then descends from
`origin/wip/prod-tree-2026-11-23` at `23efc65`. Local does not descend from that branch.
EC2 HEAD is not present in the local repository and is not pushed to the remote branch list.

### 2.3 Remote branches seen on EC2

EC2 remote tracking includes `origin/wip/collector-tree-2026-11-23` and
`origin/wip/prod-tree-2026-11-23`, but not `origin/wip/ledger-step1`. Therefore the EC2
current branch is local-only and has not been pushed.

## 3. EC2 uncommitted work inventory

Counts: 117 entries total. 56 modified, 15 deleted, 46 untracked.

### 3.1 Modified tracked files

Core server and storage:
- `server.py`
- `STATUS.md`
- `rag/build_context.py`
- `scripts/blm_health_monitor.py`

BLM v4 application, betting, execution, analytics, monitoring:
- `blm_v4/api.py`
- `blm_v4/auth/seed.py`
- `blm_v4/auth/store.py`
- `blm_v4/betting/api.py`
- `blm_v4/betting/config.py`
- `blm_v4/betting/executor.py`
- `blm_v4/betting/fast_lane.py`
- `blm_v4/betting/fixture_context.py`
- `blm_v4/betting/ladder.py`
- `blm_v4/betting/position.py`
- `blm_v4/betting/precheck.py`
- `blm_v4/betting/provider.py`
- `blm_v4/betting/qualify.py`
- `blm_v4/betting/slate.py`
- `blm_v4/betting/stake.py`
- `blm_v4/betting/store.py`
- `blm_v4/betting/worker.py`
- `blm_v4/calibration.py`
- `blm_v4/classifications.py`
- `blm_v4/clean_metrics.py`
- `blm_v4/dashboard/static/dashboard.js`
- `blm_v4/dashboard/static/index.html`
- `blm_v4/dashboard/static/slate.html`
- `blm_v4/dashboard/static/styles.css`
- `blm_v4/event_parser.py`
- `blm_v4/execution/browser_bridge.py`
- `blm_v4/execution/store.py`
- `blm_v4/live_analytics/competition_pace.py`
- `blm_v4/live_analytics/fingerprint_c5.py`
- `blm_v4/live_analytics/fingerprint_stats.py`
- `blm_v4/live_analytics/line_reference.py`
- `blm_v4/live_analytics/line_reference_worker.py`
- `blm_v4/live_analytics/pace_reference_worker.py`
- `blm_v4/live_analytics/service.py`
- `blm_v4/monitoring/health.py`
- `blm_v4/pace_projector.py`
- `blm_v4/projection.py`
- `blm_v4/result_reconciler.py`
- `blm_v4/result_verifier.py`
- `blm_v4/results_fetcher.py`
- `blm_v4/scorecard.py`
- `blm_v4/settle_worker.py`
- `blm_v4/trade_cohorts.py`
- `blm_v4/wal_hygiene.py`

Tests:
- `tests/conftest.py`
- `tests/test_account_identity_auto_2026_11_09.py`
- `tests/test_autobet_pre_runtime.py`
- `tests/test_betting_manual_contract.py`
- `tests/test_fast_lane_2026_10_28.py`
- `tests/test_fixture_context.py`
- `tests/test_result_reconciliation.py`
- `tests/test_ws_market.py`

### 3.2 Deleted tracked files

- `blm_v4/betting/watchdog.py`
- `blm_v4/dashboard/static/ledger.css`
- `blm_v4/dashboard/static/ledger.html`
- `blm_v4/dashboard/static/ledger.js`
- `blm_v4/ledger.py`
- `blm_v4/live_analytics/reference_worker.py`
- `blm_v4/live_analytics/score_provability.py`
- `blm_v4/timing.py`
- `blm_v4/util.py`
- `blm_v4/workers.py`
- `tests/known_failures.txt`
- `tests/test_alert_score_and_line_2026_11_23.py`
- `tests/test_betting_claim_reclaim_2026_11_23.py`
- `tests/test_execution_observability_2026_11_23.py`
- `tests/test_ledger_step1_2026_11_23.py`

### 3.3 Untracked files (new work)

New betting modules:
- `blm_v4/betting/class_perf.py`
- `blm_v4/betting/classes.py`
- `blm_v4/betting/cohort_select.py`
- `blm_v4/betting/cohort_units.py`
- `blm_v4/betting/identity_watch.py`
- `blm_v4/betting/live_z.py`
- `blm_v4/betting/z_cohort.py`

New app modules:
- `blm_v4/memory_hygiene.py`
- `blm_v4/projection_tracker.py`
- `blm_v4/wal_probe.py`

Documentation:
- `docs/AGENT_HANDOFF.md` (pointer only; not a second state source)
- `docs/COHORT_KEY_2026-11-26.md`
- `docs/analysis/IMPLEMENTATION_PLAN_2026-12-17.md`
- `docs/analysis/INFRASTRUCTURE_AUDIT_2026-12-17.md`
- `docs/directives/HEADLESS-EXECUTOR-2026-11-23.md`

Peak / Running-Minimum related:
- `ml/peak_runmin_directive.md`

RAG:
- `rag/blm_expert/Modelfile`
- `rag/blm_expert/README.md`
- `rag/blm_expert/SYSTEM_PROMPT.md`
- `rag/blm_expert/blm_ask.py`

Scripts:
- `scripts/blm_stats_parity_check.py`
- `scripts/blm_stats_parity_probe.py`
- `scripts/blm_stats_parity_snapshot.json`

Tests:
- 26 new test files listed in Appendix A.

Other:
- `.agents/lease.yaml`
- `backups/voice-20261128/dashboard.js.20261128T075242Z`

### 3.4 Potentially valuable EC2-only work

- Ledger and betting changes: large modifications to slate, store, fast lane, executor,
  qualify, and provider. These may contain production fixes not present locally.
- New cohort, class performance, identity watch, live Z, and projection tracking modules.
- New analytics and health monitoring changes.
- New tests for cohort overlays, identity watch, health, line reference, projection,
  slate, and Z cohorts.
- RAG prompt and helper files for `blm-expert`.
- Infrastructure and implementation plan documents.
- A Peak/Running-Minimum directive for the local model, but not the research scripts or
  model artefacts.

### 3.5 EC2 work that deletes or renames concepts

- Deletes `blm_v4/ledger.py`, `blm_v4/workers.py`, `blm_v4/timing.py`, `blm_v4/util.py`,
  `blm_v4/betting/watchdog.py`, and several live-analytics helper files.
- Deletes ledger CSS/HTML/JS and several tests.
- These deletions may be intentional refactors or may remove still-needed functionality.
  They must be reviewed before any merge.

## 4. Peak / Running-Minimum work on both sides

### 4.1 Local repository

Present and committed:
- `scripts/peak_runmin_research.py`
- `scripts/peak_runmin_research_v2.py`
- `tests/test_peak_runmin_research_2026_12_18.py`
- `tests/test_peak_runmin_research_v2_2026_12_18.py`
- `ml/models/peak_runmin_v1/` (4 models, metadata, model card)
- `ml/models/peak_runmin_v2/` (8 models, metadata, model card)
- `docs/analysis/PEAK_RUNMIN_RESEARCH_2026-12-18.md`
- `docs/analysis/PEAK_RUNMIN_RESEARCH_V2_2026-12-18.md`
- `docs/analysis/PEAK_DISTRIBUTION_CROSS_LEAGUE_RESEARCH_STANDARD.md`

Also present but uncommitted and superseded:
- `blm_v4/peak_model.py`
- `scripts/train_peak_done_model.py`
- `scripts/train_peak_band_model.py`
- `scripts/train_running_min_done_model.py`
- `scripts/train_running_min_band_model.py`
- `scripts/peak_*_2026_12_17.py`
- `ml/models/peak_done_logreg.json`
- `ml/models/peak_band_logreg.json`
- `ml/models/running_min_done_logreg.json`
- `ml/models/running_min_band_logreg.json`
- uncommitted API wiring in `blm_v4/api.py`

### 4.2 EC2 repository

- Only `ml/peak_runmin_directive.md` was found.
- No `peak_runmin_research*.py`, no v1/v2 model directories, and no v1/v2 reports were found.
- EC2 does contain RAG files for `blm-expert`, including a system prompt and ask script.

Conclusion: the Peak/Running-Minimum research and model artefacts exist on the local side,
not on EC2. EC2 has a directive for a local model to learn charts, but not the research
pipeline or trained models.

## 5. Local uncommitted work

The local repository is also not clean. It has 87 uncommitted entries:
- 17 modified tracked files.
- 70 untracked files.

Important local uncommitted items include:
- `AGENTS.md`
- `blm_v4/api.py`
- `blm_v4/collector.py`
- `blm_v4/dashboard/static/dashboard.js`
- `blm_v4/live_analytics/service.py`
- `blm_v4/live_analytics/under_alert.py`
- `blm_v4/models.py`
- `blm_v4/pace_projector.py`
- `blm_v4/storage.py`
- `candidate_finals.json`
- `prospective_health_history.jsonl`
- `scripts/rebuild_pokerbet_vacuum.sh`
- `tests/test_resulted_alerts_out_of_window.py`
- `tests/test_resulted_alerts_review.py`
- `tests/test_resulted_alerts_unprovable_states.py`
- `tests/test_resulted_panel_accordion.py`
- `tests/test_resulted_panel_filters.py`
- Peak/Running-Minimum draft files listed in section 4.1.

## 6. Backup created

A verified backup of the EC2 working tree and uncommitted changes was created. No EC2
working-tree file was modified.

Backup location: `/home/ubuntu/ec2-reconciliation-backup-2026-12-20/`

Contents:
- `branch.txt` — current branch.
- `HEAD.txt` — current commit SHA.
- `remote.txt` — remote configuration.
- `status.txt` — full `git status --porcelain=v1` output (117 entries).
- `log.txt` — last 30 commits.
- `changed-files.txt` — tracked file changes against HEAD.
- `deleted-files.txt` — deleted tracked files.
- `untracked-files.txt` — untracked files.
- `tracked-changes.patch` — full binary diff of tracked changes against HEAD (751 KB).
- `staged-changes.patch` — staged diff (empty at backup time).
- `source-tree-current.tar.gz` — current content snapshot of tracked plus untracked
  files, excluding ignored files (6.5 MB).
- `SHA256SUMS` — checksums for all backup files.

This backup preserves modified, deleted, and untracked EC2 work. It does not include the
`.git` directory or ignored runtime files such as `.venv`.

## 7. Risks

- The two repositories have diverged from a common ancestor. They are not simple
  fast-forwards of each other.
- EC2 has 117 uncommitted entries. A merge or checkout could destroy work if done
  carelessly.
- EC2 deletes several modules and tests. Some deletions may be intentional refactors;
  others may remove still-needed functionality.
- EC2 contains new modules and tests that may depend on its modified base.
- Local contains Peak/Running-Minimum research and model artefacts that EC2 does not have.
- The production staging service runs from the EC2 working tree. Changing it without
  testing can break the live dashboard/API.
- Database files are separate on EC2 and local. Code reconciliation must not be mixed
  with database copying.
- EC2 `git ls-remote` failed with host-key verification. Remote state was read from
  local `git ls-remote` and EC2 remote-tracking branches instead.

## 8. Recommended reconciliation strategy

Do not merge or deploy yet. Use this sequence.

### Phase A — Preserve and inspect

1. Keep the EC2 backup at `/home/ubuntu/ec2-reconciliation-backup-2026-12-20/`.
2. Do not run `git reset --hard`, `git clean`, or force-push on either repository.
3. Do not replace the running service.
4. Review EC2-only modules and tests before deciding whether to keep them.

### Phase B — Bring EC2 history into the local repository without changing EC2

Run these commands on the local machine. They read EC2 data but do not change EC2.

```bash
# Create a bundle on EC2 (read-only operation on EC2 working tree)
ssh ubuntu@<ec2-host> "cd /home/ubuntu/blm && git -c safe.directory=/home/ubuntu/blm bundle create /tmp/ec2-wip-ledger-step1.bundle wip/ledger-step1"

# Fetch the bundle into the local repository (does not change local working tree)
cd /home/ubuntu/BLM
git fetch /tmp/ec2-wip-ledger-step1.bundle 'refs/heads/*:refs/remotes/ec2/*'

# Inspect the common base and differences
git merge-base HEAD ec2/wip/ledger-step1
git log --oneline --decorate --graph --left-right HEAD...ec2/wip/ledger-step1
git diff --stat HEAD...ec2/wip/ledger-step1
```

### Phase C — Create an integration branch locally

```bash
cd /home/ubuntu/BLM
git checkout -b reconcile/ec2-2026-12-20
```

Then integrate in small, reviewable steps:
1. Port EC2 commits that are valuable and independent.
2. Apply selected uncommitted EC2 changes from `tracked-changes.patch` or
   `source-tree-current.tar.gz` after review.
3. Keep local Peak/Running-Minimum research, reports, and model artefacts.
4. Reconcile deleted files one by one.
5. Resolve conflicts in `server.py`, betting, analytics, tests, and static assets.

### Phase D — Apply uncommitted EC2 work safely

Use the backup, not the live EC2 tree, for review:

```bash
# Review the changed file list
cat /home/ubuntu/ec2-reconciliation-backup-2026-12-20/changed-files.txt

# Review the full tracked diff
less /home/ubuntu/ec2-reconciliation-backup-2026-12-20/tracked-changes.patch

# Extract the untracked source snapshot for comparison only
mkdir -p /tmp/ec2-untracked-review
tar -xzf /home/ubuntu/ec2-reconciliation-backup-2026-12-20/source-tree-current.tar.gz -C /tmp/ec2-untracked-review
```

Only after review should selected files be copied into the integration branch.

### Phase E — Protect the production service

- Do not restart or replace `blm-stage.service` during reconciliation.
- If a new version is approved later, deploy it only after tests pass and a rollback
  plan is ready.
- Keep `BETTING_DRY_RUN=true` and `BLM_DISABLE_COLLECTOR=1` until explicitly changed.

## 9. Verification before any future deployment

### 9.1 Required tests

- Run the full test suite on the integration branch.
- Run targeted tests for every changed module.
- Run Peak/Running-Minimum tests:
  - `tests/test_peak_runmin_research_2026_12_18.py`
  - `tests/test_peak_runmin_research_v2_2026_12_18.py`
- Run EC2-specific tests that are retained after reconciliation.
- Record the baseline of known failures and compare against it.

### 9.2 Database compatibility checks

- Compare table lists and schemas between local and EC2 databases without modifying them.
- Confirm migration requirements for any schema difference.
- Verify that `BLM_DATA_ROOT`, `BLM_POKERBET_DB`, and related paths resolve correctly.
- Do not copy production databases as part of code reconciliation.

### 9.3 Service configuration checks

- Verify `blm-stage.service` starts with the integrated code.
- Verify `BLM_DISABLE_COLLECTOR=1` remains set unless collector restoration is approved.
- Verify `BETTING_DRY_RUN=true` and `BETTING_BROWSER_SUBMIT=false`.
- Verify port 2262 behaviour and health endpoint.
- Verify Ollama and model availability if LLM features are used.

### 9.4 Rollback procedure

- Keep the current EC2 commit SHA: `a57c0a84d100f3067d42cc02415889d3276501b6`.
- Keep the backup at `/home/ubuntu/ec2-reconciliation-backup-2026-12-20/`.
- If deployment fails, restore the EC2 working tree from the backup and restart
  `blm-stage.service`.
- If the service cannot start, revert to the saved commit and run the previous service
  configuration.

### 9.5 Production safety checks

- No betting submission may be enabled during reconciliation.
- No production database may be modified.
- No service restart may occur without approval.
- All valuable work must remain recoverable from the backup.
- The final integrated branch must be reviewed before deployment.

## 10. Conclusion

The local and EC2 repositories are both active and valuable. They share a common
ancestor at `03b242eafdd4b6af65f25a4ae2eed89b2b942dcb`, but they have diverged.
EC2 contains substantial uncommitted ledger, betting, analytics, testing, and RAG work.
Local contains Peak/Running-Minimum research, model artefacts, and recent reports.
EC2 does not contain the Peak/Running-Minimum research pipeline or model artefacts.

No merge or deployment was performed. The EC2 working tree was backed up. The next step
is operator approval of the reconciliation strategy.

## Appendix A — Full EC2 uncommitted status (117 entries)

The complete list is stored in
`/home/ubuntu/ec2-reconciliation-backup-2026-12-20/status.txt`. The same entries are
listed below.

```
M STATUS.md
 M blm_v4/api.py
 M blm_v4/auth/seed.py
 M blm_v4/auth/store.py
 M blm_v4/betting/api.py
 M blm_v4/betting/config.py
 M blm_v4/betting/executor.py
 M blm_v4/betting/fast_lane.py
 M blm_v4/betting/fixture_context.py
 M blm_v4/betting/ladder.py
 M blm_v4/betting/position.py
 M blm_v4/betting/precheck.py
 M blm_v4/betting/provider.py
 M blm_v4/betting/qualify.py
 M blm_v4/betting/slate.py
 M blm_v4/betting/stake.py
 M blm_v4/betting/store.py
 D blm_v4/betting/watchdog.py
 M blm_v4/betting/worker.py
 M blm_v4/calibration.py
 M blm_v4/classifications.py
 M blm_v4/clean_metrics.py
 M blm_v4/dashboard/static/dashboard.js
 M blm_v4/dashboard/static/index.html
 D blm_v4/dashboard/static/ledger.css
 D blm_v4/dashboard/static/ledger.html
 D blm_v4/dashboard/static/ledger.js
 M blm_v4/dashboard/static/slate.html
 M blm_v4/dashboard/static/styles.css
 M blm_v4/event_parser.py
 M blm_v4/execution/browser_bridge.py
 M blm_v4/execution/store.py
 D blm_v4/ledger.py
 M blm_v4/live_analytics/competition_pace.py
 M blm_v4/live_analytics/fingerprint_c5.py
 M blm_v4/live_analytics/fingerprint_stats.py
 M blm_v4/live_analytics/line_reference.py
 M blm_v4/live_analytics/line_reference_worker.py
 M blm_v4/live_analytics/pace_reference_worker.py
 D blm_v4/live_analytics/reference_worker.py
 D blm_v4/live_analytics/score_provability.py
 M blm_v4/live_analytics/service.py
 M blm_v4/monitoring/health.py
 M blm_v4/pace_projector.py
 M blm_v4/projection.py
 M blm_v4/result_reconciler.py
 M blm_v4/result_verifier.py
 M blm_v4/results_fetcher.py
 M blm_v4/scorecard.py
 M blm_v4/settle_worker.py
 D blm_v4/timing.py
 M blm_v4/trade_cohorts.py
 D blm_v4/util.py
 M blm_v4/wal_hygiene.py
 D blm_v4/workers.py
 M rag/build_context.py
 M scripts/blm_health_monitor.py
 M server.py
 M tests/conftest.py
 D tests/known_failures.txt
 M tests/test_account_identity_auto_2026_11_09.py
 D tests/test_alert_score_and_line_2026_11_23.py
 M tests/test_autobet_pre_runtime.py
 D tests/test_betting_claim_reclaim_2026_11_23.py
 M tests/test_betting_manual_contract.py
 D tests/test_execution_observability_2026_11_23.py
 M tests/test_fast_lane_2026_10_28.py
 M tests/test_fixture_context.py
 D tests/test_ledger_step1_2026_11_23.py
 M tests/test_result_reconciliation.py
 M tests/test_ws_market.py
?? .agents/
?? backups/voice-20261128/
?? blm_v4/betting/class_perf.py
?? blm_v4/betting/classes.py
?? blm_v4/betting/cohort_select.py
?? blm_v4/betting/cohort_units.py
?? blm_v4/betting/identity_watch.py
?? blm_v4/betting/live_z.py
?? blm_v4/betting/z_cohort.py
?? blm_v4/memory_hygiene.py
?? blm_v4/projection_tracker.py
?? blm_v4/wal_probe.py
?? docs/AGENT_HANDOFF.md
?? docs/COHORT_KEY_2026-11-26.md
?? docs/analysis/
?? docs/directives/HEADLESS-EXECUTOR-2026-11-23.md
?? ml/peak_runmin_directive.md
?? rag/blm_expert/
?? scripts/blm_stats_parity_check.py
?? scripts/blm_stats_parity_probe.py
?? scripts/blm_stats_parity_snapshot.json
?? tests/test_autobet_blind_transport_rewire_2026_11_24.py
?? tests/test_bet_classes_2026_11_26.py
?? tests/test_candidate_finals_2026_12_05.py
?? tests/test_clean_projection_input_2026_12_04.py
?? tests/test_cohort_overlays.py
?? tests/test_cohort_stake_money_cap_2026_11_26.py
?? tests/test_game_id_ledger_links_2026_11_26.py
?? tests/test_health_market_coverage_denominator_2026_11_27.py
?? tests/test_health_slate_freshness_2026_12_05.py
?? tests/test_identity_watch_2026_11_26.py
?? tests/test_line_reference_first_line_cache_2026_11_27.py
?? tests/test_line_reference_no_table_fallback_2026_11_27.py
?? tests/test_operator_restart_2026_11_26.py
?? tests/test_pace_game_clock_2026_12_04.py
?? tests/test_projection_calibration_2026_12_05.py
?? tests/test_projection_error_tracker_2026_12_05.py
?? tests/test_projection_no_placeholder_2026_12_04.py
?? tests/test_qualifying_bets_full_ledger_2026_12_05.py
?? tests/test_reclaim_adopts_claimed_row_2026_11_24.py
?? tests/test_restart_and_mode_ui_2026_11_26.py
?? tests/test_slate_live_source_2026_11_30.py
?? tests/test_slate_singleflight_2026_11_26.py
?? tests/test_z_archive_unavailable_2026_12_01.py
?? tests/test_z_cohort_qualify.py
?? tests/test_z_repeat_guard_2026_12_01.py
```

