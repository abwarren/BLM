# BLM Strategy V2 — Final Findings

**Scope:** LOCAL ONLY. Research-only. No production changes.

## Decision

**NOT SCORABLE — PIPELINE READY — OUTCOMES UNAVAILABLE**

The evaluation pipeline works. Independently verified OOS settlements are
insufficient to calculate profitability. No strategy is promoted or changed.

## Answers to required questions

1. **Which existing fingerprint performs best?** Unknown. No fingerprint has a
   verified out-of-sample profitability result. C2 is the only one evaluable on
   clean data and shows 1,819 accepted (fewer than baseline), but 0 verified
   outcomes.

2. **Does any fingerprint outperform the baseline?** Not scorable. 0 verified
   outcomes for baseline and for all fingerprint configurations.

3. **Do combinations improve results or simply duplicate existing signals?** Not
   scorable. C1 was unavailable for all base entries (league-average pace not
   reconstructable for these games). C3/C5/R2 not evaluable (Q3 refs absent).

4. **Which provider has the strongest evidence?** Neither in out-of-sample.
   In-sample only (train): CYBER 86 verified games (55.8% win rate, -8.37% ROI
   overall CYBER; +3.63% ROI on verified-only subset, in-sample). BETUAL 4
   verified (too small). Test split is 5,707 BETUAL / 156 CYBER with 0 verified.

5. **Which entry-line ranges show the strongest results?** Not reliable.
   In-sample: 200+ lines show -13.50% ROI (n=125) — negative.

6. **Positive verified OOS ROI?** No (not scorable). 0 verified accepted OOS bets.

7. **Positive CLV?** Not scorable on OOS. In-sample overall avg CLV +0.32 pts.

8. **How many independently verified bets support the conclusion?** 0 verified
   OOS bets. 90 verified in-sample bets (train split only).

9. **Largest remaining data-quality blocker?** Raw DB is torn
   (65,600/71,969 rows readable) and repair needs 80 GB free (14 GB available).
   This blocks independently verified outcomes for the held-out test split.

10. **Should BLM retain, refine or abandon the current UNDER strategy?** Retain
    as production baseline for now; do not promote or expand. The strategy shows
    negative in-sample ROI on 156 settled games (-11.47%) and cannot be
    validated out-of-sample. Refine only after verified OOS outcomes exist.

## Acceptance criteria status

- Fingerprints inspected from source: yes.
- Production alert documented separately: yes.
- Historical claims reproduced: not reproduced as profitability; documented as
  unverified historical rates.
- Configs frozen: yes.
- Identical methodology: yes.
- Verified/unverified separated: yes.
- Provider/overlap reported: partial (C1 unavailable, C3/C5/R2 not evaluable).
- No test-set leakage: confirmed.
- No production/source DB changes: confirmed.

## Final

The 90% profitable-decision rate is not supported. No profitability claim is
made. The next blocker is raw outcome recovery and independent verification,
not model accuracy.
"""