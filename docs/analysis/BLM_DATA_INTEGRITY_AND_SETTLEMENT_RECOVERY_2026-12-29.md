# BLM Data Integrity and Settlement Recovery — 2026-12-29

**Scope:** LOCAL ONLY. EC2 is unavailable and was not contacted.
**Mode:** read-only on production/clean databases; one new read-only audit
script. No DB write, no raw recovery, no service change, no model training.

**Evidence labels**
- LOCAL VERIFIED — measured directly on this host this session.
- REMOTE VERIFIED — none.
- UNVERIFIED — not tested or not readable.
- INFERRED — reasoned from measured or documented evidence, not proved.

---

## 1. Verdict

- BETUAL_NBA market capture is **not a total loss of capture**: market
  observations are still recorded (67 for one sampled game over ~47 min on
  2026-12-03). The 89–96% "missing" share is partly a **denominator
  artifact** introduced by the 2026-12-02 fail-soft change, which started
  recording a clean projection row on every fast list tick even when no line
  was present. Absolute line-bearing projections per game fell from ~98
  (2026-12-01) to ~23 (2026-12-03), consistent with event-view rotation
  spread over more tracked games, not a hard capture stop.
- Raw `blm_pokerbet.db` recovery remains **blocked by storage**: 14 GB free
  vs the 80 GB required. No recovery was attempted.
- The untouched test split is **preserved**: 0 CYBER test games have a
  final total; the 7 BETUAL test finals are read-only and cannot be
  independently verified (no readable raw `game_results`).
- Independently verifiable final outcomes are available for **156 clean-settled
  games** (137 CYBER, 19 BETUAL, all pre-cutoff), of which 137 CYBER are in
  the train split.
- Entry-price / settlement / ROI / CLV on those 156 games: win rate 47.4%,
  flat-stake ROI **-11.47%**, average CLV +0.32 points (CYBER) / -2.47
  (BETUAL). Research-only, in-sample; not a held-out claim.

---

## 2. BETUAL market capture investigation (LOCAL VERIFIED)

### 2.1 Measurement

Sampled 60 random BETUAL games per day (read-only, `clean_projections` +
`clean_market_observations`, indexed per-game lookups):

| Day | Games | Proj rows | With line | Missing % | Market obs |
|---|---:|---:|---:|---:|---:|
| 2026-11-29 | 60 | 8,965 | 7,530 | 16.0 | 8,196 |
| 2026-11-30 | 60 | 7,811 | 5,310 | 32.0 | 6,231 |
| 2026-12-01 | 60 | 6,018 | 5,877 | 2.3 | 6,658 |
| 2026-12-02 | 60 | 3,265 | 561 | 82.8 | 1,428 |
| 2026-12-03 | 60 | 13,755 | 1,374 | 90.0 | 3,319 |
| 2026-12-04 | 60 | 15,129 | 1,701 | 88.8 | 3,418 |

### 2.2 Interpretation

- On 2026-12-03 one sampled game (31775095) had 67 market observations
  (all `event_view`, 237.5–243.5 lines) but 310 projection rows, of which
  only 27 carried a line. The remaining 283 are fast list ticks where the
  panel row has no total line.
- Before 2026-12-02 the list path did **not** call `_record_clean` on
  deferred writes, so only event-view / WS ticks reached the clean layer and
  the missing share was low (~2–5%). From 2026-12-02 the fail-soft change
  records every list tick, including line-less ones, which inflates the
  missing share while improving slate freshness.
- Absolute market observations per game fell from ~111 (2026-12-01) to ~55
  (2026-12-03). BETUAL daily game counts rose (897 on 2026-12-01 vs 1,263
  on 2026-12-03), so event-view rotation covers each game less often.
- **Conclusion (INFERRED):** the step change on 2026-12-02 is mostly a
  denominator/coverage change from fail-soft writes plus higher game load,
  not a hard stop of capture. CYBER capture is healthy (~1.7% missing).
  No code change to capture semantics was made this session; changing
  `clean_metrics` to carry a stale line would alter the documented
  `MISSING` invariant and the eligibility gate, and is deferred to an
  authorized change with tests.

---

## 3. Raw database recovery requirement (LOCAL VERIFIED)

- Free space: 14 GB (95% used). Recovery protocol requires ≥ 80 GB free.
- Raw DB: `blm_pokerbet.db` 66 GB, torn; `blm_metrics_clean.db` 17 GB.
- Candidate reclaim (read-only inventory, no deletion performed):
  - `/home/ubuntu/*.iso` (Windows11 + Windows installer) ~20.8 GB
  - `/home/ubuntu/VirtualBox VMs` ~8.1 GB
  - `/home/ubuntu/blm-exec-gx`, `blm_mail_extraction`, `moss-env` ~4.7 GB
  - BLM `backups/` 724 MB (small pre-Dec snapshots; none cover Dec)
  - BLM `ml/` 109 MB
- Recovery is reparable in principle by salvage to a location with ≥ 80 GB
  free. No forensic working copy was created. Originals untouched.
- WAL/SHM files left untouched. No VACUUM, repair, or deletion.

---

## 4. Test-split preservation (LOCAL VERIFIED)

Chronological splits (unchanged, from `research_pipeline.py`):
- train: `first_seen < 2026-12-03T19:12Z`
- val: `2026-12-03T19:12Z .. 2026-12-12T04:48Z`
- test: `2026-12-12T04:48Z .. 2026-12-18T09:42:39Z`

Settled games by split (clean, `final_total` present, `FINAL`, pre-cutoff):

| Split | BETUAL_NBA | CYBER_2K26 |
|---|---:|---:|
| train | 6 | 137 |
| val | 6 | 0 |
| test | 7 | 0 |

- 0 CYBER test games have a final total. The untouched test split is
  preserved; no outcome leaked into validation.
- All 137 CYBER settled games are in the train split.

---

## 5. Independently verifiable final outcomes (LOCAL VERIFIED)

- Clean-settled population: 156 games (137 CYBER, 19 BETUAL), all pre-cutoff.
- Raw `game_results` is unreadable on the torn DB (`database disk image is
  malformed`); `result_reconciliation` reads 0 rows. Only 90 of the 156
  have a strict trustworthy raw-to-clean link (87 CYBER, 3 BETUAL).
- The 7 BETUAL test finals have no readable raw `game_results` row, so they
  cannot support settlement validation either.
- External/authoritative source for results is the eu-swarm WebSocket feed
  (per `AGENTS.md` §5.4); the results-page DOM is fallback only. No live
  feed access was attempted this session.

---

## 6. Entry price / settlement / ROI / CLV (research-only)

Script: `blm_v4/anticipatory_opportunity/entry_price_roi_audit.py`
Output: `analysis/entry_price_roi_audit_2026-12-29.json`

Method: for each clean-settled game, take the first VALID observation with
progress >= 70% that carries a market line as the UNDER entry; settle
against `final_total`; flat 1-unit stake using the captured under price;
CLV = entry line − closing line (last VALID observation with a line).

| Cohort | n | With price | Win rate | ROI % | Avg CLV (pts) |
|---|---:|---:|---:|---:|---:|
| Overall | 156 | 154 | 47.4% | -11.47 | +0.32 |
| CYBER_2K26 (train) | 137 | 137 | 48.9% | -8.37 | +0.67 |
| BETUAL_NBA (train) | 6 | 4 | 25.0% | -52.50 | -4.75 |
| BETUAL_NBA (val) | 6 | 6 | 33.3% | -43.33 | -3.17 |
| BETUAL_NBA (test) | 7 | 7 | 42.9% | -21.43 | -0.57 |

- No pushes occurred (no final total exactly equaled the entry line).
- These are in-sample research diagnostics on settled games; they are **not**
  a held-out profitability claim and do not validate the 90% target.

---

## 7. Next actions

1. Free ≥ 80 GB (reclaim candidates above) and run the authorized salvage
   rebuild of `blm_pokerbet.db`; then re-link the ~40.3k raw-OK window games
   and confirm raw + clean rows persist.
2. Keep the untouched test split untouched; profitability validation requires
   settled outcomes on held-out games.
3. Fix BETUAL capture scheduling (event-view rotation) only after raw repair;
   measure daily missing rate before/after. Do not backfill historical prices.
4. Resolve the 11 failing targeted tests in a separate authorized change
   (do not weaken assertions).
5. If research continues, rebuild game-level labels on verified train data
   and record predictions in the append-only ledger.

---

## 8. Files changed this session

- `blm_v4/anticipatory_opportunity/entry_price_roi_audit.py` (new, read-only)
- `analysis/entry_price_roi_audit_2026-12-29.json` (new)
- `docs/analysis/BLM_DATA_INTEGRITY_AND_SETTLEMENT_RECOVERY_2026-12-29.md` (new)
- `STATUS.md`
"""