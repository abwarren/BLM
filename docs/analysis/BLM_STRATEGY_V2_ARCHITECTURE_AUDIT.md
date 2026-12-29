# BLM Strategy V2 — Architecture Audit

**Scope:** LOCAL ONLY. Research-only. No production changes.
**Source of truth:** code, not comments.

## 1. Layer 1 — UNDER alert (production trigger)

File: `blm_v4/live_analytics/under_alert.py`.

The production UNDER trigger (directive 2026-09-14):
- progress_pct >= 75.0 (ALERT_PROGRESS_PCT)
- required_pts_per_min > league_average_pace * 1.04 (STRICT, relative margin)

That is the whole statistical rule. No 50% tier, no actual_pace leg.

Gates (technical, data-integrity / live-market), supplied by caller as `eligible`
from `under_alert_eligibility`:
- game must be genuinely live AND market line LIVE.
- Missing/non-finite input → active=False (fail closed).
- Missing league reference → active=False.

Strategy profiles (BLM_ALERT_PROFILE env): production_2026_09_14 (default, no
extra gates) and pace_vol_2026_11_11 (margin 1.12, progress 75-95, under price >=1.50,
market age <=30s). Profile narrows the same rule; never changes checkpoint identity,
trigger line, settlement.

Q3 break (2026-09-18): additional checkpoint at 75.0% progress, same condition,
using triggered_line and quarter_minutes. Own identity "Q3_BREAK".

Checkpoint identity: progress thresholds 25/50/75. Frozen trigger line supplied by
caller from trigger_observation authority; never moves.

## 2. Layer 2 — C-series fingerprints (contextual, not alerts)

File: `blm_v4/live_analytics/under_fingerprints.py` (evaluate_fingerprints) and
`blm_v4/live_analytics/fingerprint_c5.py`.

Fingerprints are enrichment labels on the UNDER alert. They never create or gate
production alerts. Three-state semantics: TRUE / FALSE / UNAVAILABLE (fail closed).

Active fingerprints (FINGERPRINT_KEYS): C1, C2, C3, C5, R2.
- C1: 1.10 <= required_pts_per_min / league_average_pace < 1.20
- C2: recent_pace_3m - actual_pts_per_min <= -0.5
- C3: required_pts_per_min / league_average_pace > 1.04 AND q3_ratio < 1.00
- C5: required_pts_per_min / league_average_pace > 1.10 AND q3_ratio < 1.00
- R2: q3_ppm / q3_league_avg < 0.90

Retired composites (analysis only): C4 (C1 AND C2), C6 (C2 AND q3<avg).
Explicitly excluded: R1 (widened band [1.10,1.35), below baseline).

Inputs: required_pts_per_min, league_average_pace, q3_ppm, q3_league_avg,
recent_pace_3m, actual_pts_per_min. Multiple fingerprints can apply to one game.
Missing data → UNAVAILABLE (never TRUE).

## 3. Layer 3 — Pace / projector

Files: `blm_v4/live_analytics/pace.py`, `blm_v4/pace_projector.py`,
`blm_v4/live_analytics/competition_pace.py`.

Pace module: pure arithmetic (actual_pace, required_pace, pace_gap, etc.), None on
missing/undefined inputs. No betting semantics.

Competition pace: league_average_pace = mean of (final_total / regulation_minutes)
over settled OK finals, partitioned by competition_slug (never global). Read-only,
cached 300s. Missing table/column → empty reference (no alert).

Pace projector: computes required_pts_per_min, actual_pts_per_min, progress,
market line, market age, and recent pace (1m/2m/3m/5m), pace acceleration,
trajectory. Clean observations persist these.

## 4. Separation of concerns

- Alert (layer 1) decides active/passive. Fingerprints (layer 2) label context.
- Pace (layer 3) supplies operands. No fingerprint gates the alert.
- Production alert decision is `under_alert_state(...)` verbatim.

## 5. Historical performance claims

Historical rates in comments (C1 88.24% N=17, C2 74.77% N=111, etc.) are
read-only analysis results, not production accuracy. Not independently reproduced
on verified settlements. Small samples. Not proof of profitability.
"""