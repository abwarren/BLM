# Peak Value API Integration — Report (2026-12-24)

## Status

INTEGRATED — VERIFICATION COMPLETE (targeted tests + runtime checks).
Model approval remains separate and pending (C0001/C0002 AWAITING_QA).

## Files modified (this integration)

- `blm_v4/api.py` — added `_peak_value_prediction` helper and a
  `peak_value_prediction` field to the live game response. Uses the
  tested `blm_v4.peak_value_model.predict_all`. Fail-closed on missing
  inputs.

No other file was changed by this integration step.

## Ownership note

`blm_v4/api.py` already carried uncommitted changes from other agents
(peak done/band helpers and other edits). This integration added only
the `_peak_value_prediction` helper and one response field. Those
pre-existing changes were not reverted or overwritten.

## Prediction targets served

`peak_value_prediction` returns (when inputs suffice):

- `eventual_peak_value` — band, probability, estimate, future peak
  value, future delta, uncertainty interval.
- `eventual_min_value` — band, probability, estimate, future min value,
  future delta, uncertainty interval.
- `peak_progress` — predicted peak progress band + probability.
- `min_progress` — predicted min progress band + probability.

When inputs are insufficient (empty series, missing live line, no
projection row, unknown game), the field is `null`. No prediction is
manufactured.

## Causality

Predictions use only rows available up to the current game timestamp
(`peak_model.series_for_game` ordered series; fallback to the current
projection row). No future data is used.

## Tests run

- `BLM_ALLOW_HEAVY_TESTS=1 python3 -m pytest tests/test_peak_value_model.py -q`
  → 6 passed in 3.56s.
- `python3 -c "import blm_v4.api"` → OK.
- Runtime checks (read-only):
  - Real game (source 29211182, 95 rows): all four targets present.
  - Missing projection row with valid series: predictions returned.
  - Projection-row fallback (no series): predictions returned.
  - Empty input / None live line: all targets null.
  - Unknown game id: field null (fail-closed).
  - Missing both inputs: field null.

## Dashboard

The dashboard does not currently render peak/min predictions (it did not
before this change either). The new field is additive in the API
response; existing dashboard functions are unaffected. Rendering the new
field in the UI is a separate frontend task.

## API latency

Prediction helpers run in-process using cached model JSON and a single
series lookup. No new network calls. Latency impact is negligible and
bounded by the existing `_peak_prediction` path.

## Git state

Branch: fix/persistence-drop-window-2026-11-23
Commit (HEAD): 5b835a5
Remote: git@github.com:abwarren/BLM.git
Push status: VERIFIED (prior work)

The `api.py` change is intentionally left UNCOMMITTED because the file
carries other agents' uncommitted work that cannot be separated cleanly
with file-level git operations. Committing now would include their
changes. Recovery command once ownership is settled:

    git add blm_v4/api.py
    git commit -m "Wire peak_value_prediction (four targets) into live API"
    git push origin fix/persistence-drop-window-2026-11-23

## Remaining blockers

- Independent model QA (DeepSeek) for v1/v2 and the new module.
- Full-population rerun once storage/torn-DB blockers clear.
- Dashboard rendering of the new field (frontend task).
- Settlement coverage (~162 games) for EV/profitability evaluation.
- Promotion decision (out of scope for this integration).
