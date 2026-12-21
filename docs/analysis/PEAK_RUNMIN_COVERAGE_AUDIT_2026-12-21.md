# Peak / Running-Minimum Coverage Audit — v1 (UNREVIEWED — NOT APPROVED)

- Generated: 2026-12-21T06:18:52.590608+00:00
- Git base SHA: `7b728c865ee9be56897cd91fbf38e73b5e51d73c`
- Label version: `peak-runmin-coverage-v1`
- Database: `/home/ubuntu/BLM/blm_metrics_clean.db`
- Games scanned: 2000 (limit=2000, seed=42)
- QA state: **AWAITING_QA**
- Production status: research only — NOT promoted, NOT wired into decision logic

## H0 — Coverage (per classification)

| classification | raw | with proj | no proj | adequate | excluded | with final_total | below peak (of final) |
|---|---:|---:|---:|---:|---:|---:|---:|
| BETUAL_NBA | 1912 | 1907 | 5 | 1819 | 93 | 0 | 0 |
| CYBER_2K26 | 88 | 88 | 0 | 82 | 6 | 4 | 3 |

Exclusion reasons:
- BETUAL_NBA: {'insufficient_valid_line_rows': 93}
- CYBER_2K26: {'insufficient_valid_line_rows': 6}

## H1 — Descriptive peak profile (adequate games only)

| classification | n | n_with_final | peak_prog_mean | peak_prog_median | peak_to_final_mean | share_below_peak |
|---|---:|---:|---:|---:|---:|---:|
| BETUAL_NBA | 1819 | 0 | 49.72374931280923 | 50.0 | None | None |
| CYBER_2K26 | 82 | 4 | 45.437753658536586 | 47.15625 | 12.5 | 0.75 |

Peak-progress band histogram (adequate games, bands 0..9):
- BETUAL_NBA: [104, 205, 248, 168, 160, 183, 196, 180, 188, 187]
- CYBER_2K26: [15, 7, 5, 9, 8, 11, 5, 6, 8, 8]

## H2 — Peak-progress histogram (all adequate games)

- BETUAL_NBA: [104, 205, 248, 168, 160, 183, 196, 180, 188, 187]
- CYBER_2K26: [15, 7, 5, 9, 8, 11, 5, 6, 8, 8]

## Interpretation and limitations
- Read-only audit; no DB writes, no model promotion, no production wiring.
- final_total is sparsely populated (see counts); peak-to-final metrics apply only to the settled subset. Do not treat settled-game counts as backtested-game counts (standard section 3.7).
- Adequacy threshold (MIN_VALID_LINE_ROWS) is preregistered in this script; changes require a documented decision.
- Sample is bounded by --limit; full-population run required before any conclusion.
- Operator's reported '>95% below peak' observation is a hypothesis to verify, not an established result (standard section 1).
