# BLM Testing and Validation

**Audit date:** 2026-12-29
**Host:** `portable-ubuntu`, repo `/home/ubuntu/BLM`, no code or test was modified.

## 1. Suite size

- Test files in `tests/`: 177.
- Collected tests: **2,376** (`pytest tests --collect-only -q`; 31.9 s).
- Additional tests: `ml/tcn/tests/` (2 files, require `torch`) and
  `blm-dev/tests/` (untracked copy of tests).
- Collection warning: unknown mark `pytest.mark.slow` (test not registered),
  `PytestUnknownMarkWarning`.

## 2. Targeted model-suite run (this session)

Command:
```
python3 -m pytest tests/test_peak_runmin_research_2026_12_18.py \
  tests/test_peak_runmin_research_v2_2026_12_18.py \
  tests/test_peak_runmin_coverage_audit_2026_12_21.py \
  tests/test_peak_value_model.py tests/anticipatory_opportunity -q
```
Result: **58 passed, 1 failed** (2.57 s).

Failure:
- `tests/test_peak_value_model.py::test_predict_all_four_targets`
  - Expected keys `{eventual_peak_value, peak_progress, eventual_min_value, min_progress}`.
  - The **uncommitted working-tree rewrite** of `blm_v4/peak_value_model.py`
    (another agent's change, left untouched) returns different keys.
  - Classification: **NEW failure caused by uncommitted work**, not a
    pre-existing baseline failure. Cause identified; not fixed here.

TCN tests: `ml/tcn/tests/test_model.py` fails at collection with
`ModuleNotFoundError: No module named 'torch'`. `torch`, `lightgbm` and
`xgboost` are **not installed** on this host. Training/evaluation of the
LightGBM and TCN artefacts cannot be reproduced locally without installing
dependencies.

## 3. Full-suite run

A full `pytest tests -q` run was started on the audit host
(output `/tmp/blm_full_suite_2026-12-29.log`). **It did not complete.**

- The run advanced to about **40% (≈950 of 2,376 tests)** and then produced
  no further output for ~22 minutes.
- The run was killed by its 1,500 s timeout (exit code 124).
- **51 failures** were shown in the completed portion (F markers). The known
  pre-existing failures (forensic relative-pace freeze, prospective freeze)
  appear early in the output; the other failure names were not printed because
  pytest did not reach its summary section.
- **Stall located (confirmed by verbose probe):** the run hangs in
  `tests/test_forensic_relative_pace_freeze.py::test_eligibility_gate_2_5_is_inclusive_and_absolute`.
  Running that file alone with `-v` stops on the first test (60 s timeout,
  rc=124). The nearby `test_final_result_recovery.py`, `test_fixture_context.py`
  and `test_fixture_integrity.py` pass in seconds when run alone.
  This is the same file that carries the known pre-existing failures.
- No code was changed by this audit, so all failures in this portion come from
  the existing working tree (including other agents' uncommitted changes).
- The full suite must be rerun with verbose output to name every failure and
  locate the stall.

Pre-existing baseline recorded in `AGENTS.md` §5.3 (2026-09-25):
4 failed / 1,534 passed — 3 × `test_forensic_relative_pace_freeze`,
1 × `test_prospective_freeze`. That baseline is from an older tree with
1,534 tests; the suite has since grown to 2,376 tests, so failures above the
baseline count are not attributable to this audit.

## 4. Data-integrity observations relevant to testing

- `blm_pokerbet.db` is torn (raw snapshots stop 2026-12-18T09:42:39Z).
- `final_total` populated ~164 of ~90k clean games.
- `docs/analysis/BLM_90_DAY_WINDOW_COUNTS.md` is missing although referenced
  by the 90-day readiness audit.
- `docs/analysis/PEAK_RUNMIN_TECHNICAL_AUDIT_HANDOVER_2026-12-24.md` contains
  16,238 NUL bytes (corrupt).

## 5. Missing integration coverage

- No end-to-end test exists for the research pipeline → API → dashboard path
  for the Peak Value predictions (only unit tests on the model module; the
  current API wiring is uncommitted and its test is failing).
- No backtest test (backtest report is "not started").
- No settlement-coverage integration test on real outcomes.
- No test guards the `train.py` split (train_test_split import vs chronological
  split claim).
- The uncommitted rewrite of `peak_value_model.py` has no committed test
  update — this is a regression risk in the working tree.

## 6. Full-suite result

**INCOMPLETE.** See section 3. The suite stalled at ~40% and was terminated
by timeout. Log: `/tmp/blm_full_suite_2026-12-29.log` (ephemeral, not in repo).
No tests were weakened, skipped or modified.

## 7. Verdict

- Target model tests: mostly green (58/59); one failure explained by an
  uncommitted code change.
- Full suite: not green; see master status.
- No regression introduced by this audit (documentation only).
