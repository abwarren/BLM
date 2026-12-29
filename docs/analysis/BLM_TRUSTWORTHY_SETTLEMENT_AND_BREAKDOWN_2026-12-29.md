# BLM Trustworthy Settlement, Test-Split Protection and Profitability Breakdown — 2026-12-29

**Scope:** LOCAL ONLY. EC2 is unavailable and was not contacted.
**Mode:** read-only on production/clean databases; chunked read of the torn raw DB
recovered 65,600 `game_results` rows before a malformed page stopped the scan.
No DB write, no raw repair, no service change, no model training.

**Evidence labels**
- LOCAL VERIFIED — measured directly on this host this session.
- REMOTE VERIFIED — none.
- UNVERIFIED — not tested or not readable.
- INFERRED — reasoned from measured or documented evidence, not proved.

---

## 1. Reconciliation of the 156 clean-settled games (LOCAL VERIFIED)

Clean population: 156 games with `final_total` present and `final_result_status='FINAL'`
and `first_seen <= 2026-12-18T09:42:39Z` (137 CYBER_2K26, 19 BETUAL_NBA).

Raw `game_results` scan recovered 65,600 of ~71,969 rows before a malformed
page aborted the stream. Of the 156 clean games, 113 had a raw row in the
readable portion; 43 had none.

| Verification class | n | Meaning |
|---|---:|---|
| `verified_raw_ok_agree` | **90** | raw row exists, `status='OK'`, raw total == clean total (strict trustworthy link) |
| `raw_agree_but_status_not_ok` | 10 | raw total agrees but raw status is `INVALID`/`NEEDS_RECONCILIATION` |
| `raw_total_null` | 9 | raw row exists but `final_total` is NULL |
| `score_disagreement` | 4 | raw total differs from clean total by 10–38 points |
| `no_raw_row_readable` | 43 | no raw row in the readable portion (may exist in unreadable chunks) |
| **Total** | **156** | |

- The 90 strict links (86 CYBER + 4 BETUAL) match the prior audit's 90 within
  cohort (87/3) up to scan completeness; the readable portion missed 4,469 rows.
- The 4 score disagreements (CYBER) have raw totals 10–38 points lower; clean
  values were not overwritten.
- All 43 unreadable + 10 status-mismatch + 9 null + 4 disagreement = 66 games
  are **not** independently verifiable from raw evidence today.

By split:

| Split | n | verified_raw_ok_agree | not verifiable |
|---|---:|---:|---:|
| train | 143 | 90 | 53 |
| val | 6 | 0 | 6 |
| test | 7 | 0 | 7 |

---

## 2. Test-split protection (LOCAL VERIFIED)

- The untouched test split (`2026-12-12T04:48Z .. 2026-12-18T09:42:39Z`)
  contains **0 CYBER** settled games and **7 BETUAL** settled games.
- None of the 7 BETUAL test finals has a readable raw `game_results` row in the
  recovered 65,600 rows. They are therefore **not independently verifiable**
  and cannot support settlement-based evaluation.
- Entry prices exist for all 7 (captured under price 1.75–1.95, lines
  197.5–210.5); their flat-stake UNDER result is 3 wins / 4 losses, ROI
  -21.43%, avg CLV -0.57 points.
- Conclusion: the test split is preserved (no outcome leaked), but it has no
  verified settlement. Profitability validation on a held-out split remains
  blocked until raw repair or an independent result source.

---

## 3. Profitability breakdown (research-only, in-sample)

Script: `blm_v4/anticipatory_opportunity/entry_price_roi_audit.py` (entry at
first VALID observation with progress >= 70% carrying a market line; UNDER bet;
flat 1-unit stake at the captured under price; CLV = entry line − closing line).

Overall (156 games, 154 with an entry price): win rate 47.4%, ROI -11.47%,
avg CLV +0.32 pts.

### 3.1 By provider

| Provider | n | Win rate | ROI % | Avg CLV |
|---|---:|---:|---:|---:|
| CYBER_2K26 | 137 | 48.9% | -8.37 | +0.67 |
| BETUAL_NBA | 19 | 35.3% | -36.47 | -2.47 |

### 3.2 By entry progress band

| Band | n | Win rate | ROI % |
|---|---:|---:|---:|
| 70–80% | 152 | 47.4% | -11.46 |
| 80–90% | 1 | 0.0% | -100.00 |
| 90–100% | 1 | 100.0% | +75.00 |

(Entry at >=70% almost always occurs in the 70–80 band; later entries are rare.)

### 3.3 By entry line

| Entry line | n | Win rate | ROI % | Avg CLV |
|---|---:|---:|---:|---:|
| < 180 | 9 | 33.3% | -38.89 | -4.56 |
| 180–190 | 3 | 100.0% | +80.00 | +1.67 |
| 190–200 | 17 | 52.9% | +1.82 | +4.12 |
| >= 200 | 125 | 46.4% | -13.50 | +0.13 |

### 3.4 By under price (odds)

| Under price | n | Win rate | ROI % | Avg CLV |
|---|---:|---:|---:|---:|
| < 1.80 | 25 | 52.0% | -10.60 | +1.08 |
| 1.80–1.90 | 53 | 50.9% | -6.70 | +2.09 |
| 1.90–2.00 | 54 | 44.4% | -14.17 | -0.70 |
| >= 2.00 | 22 | 40.9% | -17.36 | -2.27 |

### 3.5 By model edge proxy (fair total − market line)

Opportunity-engine confidence is not stored for these settled games (the OE
research ledger holds predictions but no outcomes). The proxy below is the
clean layer's `market_fair_difference` (model fair total minus market line)
at the entry observation.

| |fair − market| | n | Win rate | ROI % | Avg CLV |
|---|---:|---:|---:|---:|
| < 2 pts | 13 | 46.2% | -17.31 | +2.15 |
| 2–5 pts | 5 | 20.0% | -62.00 | -5.80 |
| >= 5 pts | 136 | 48.5% | -9.06 | +0.38 |

By edge sign: model-higher (fair > line) 12 games, win rate 41.7%, ROI -22.92%;
model-lower 138 games, win rate 48.6%, ROI -9.25%.

### 3.6 Verified-raw-only subset (90 games)

Restricting to the 90 strict trustworthy links: win rate 55.1%, ROI +3.63%,
avg CLV +1.43 pts. All 90 are in the train split, so this is in-sample
and cannot be treated as out-of-sample profitability.

---

## 4. Key findings

1. The unverified 66 games (43 unreadable + 23 status/null/disagreement) have
   materially worse outcomes than the 90 verified games. The negative overall
   ROI is driven by the unverified population.
2. The trustworthy subset is entirely in the train split, so no out-of-sample
   ROI claim is possible today.
3. The OE signal (AUC 0.58 at game level) does not translate into positive
   ROI on the full settled population; the apparent positive ROI on the 90
   verified games is in-sample and small.
4. Entry odds and entry line show the expected direction (lower under prices
   and higher lines associate with worse ROI), but sample sizes in the
   favourable buckets are tiny (n=3 for 180–190).

---

## 5. Git push status (correction)

The earlier "push pending" note in `STATUS.md` was stale. The milestone commit
and the follow-up STATUS commit were both pushed successfully:
`fix/persistence-drop-window-2026-11-23` → `9503d52` (REMOTE VERIFIED this
session). Working tree still contains other agents' uncommitted files, which
were not touched.

---

## 6. Next actions

1. Do not expand the model or train another model.
2. Repair `blm_pokerbet.db` (≥ 80 GB free) to make the 43 unreadable + 23
   mismatched/null settlements independently verifiable.
3. Obtain independently verified final outcomes for held-out (test-split) games
   before any out-of-sample ROI claim.
4. Separate OE confidence from market fair difference; store opportunity
   confidence alongside entries for future breakdowns.
5. Resolve the 11 failing targeted tests in a separate authorized change.

---

## 7. Files changed this session

- `analysis/settlement_reconciliation_156_2026-12-29.json` (new)
- `docs/analysis/BLM_TRUSTWORTHY_SETTLEMENT_AND_BREAKDOWN_2026-12-29.md` (new)
- `STATUS.md`
"""