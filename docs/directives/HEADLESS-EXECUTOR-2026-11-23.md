# DIRECTIVE — BLM headless executor (stage only)

Issued: 2026-11-23
Scope: blm-stage-cpt (15.240.220.237)
Prod: READ-ONLY — no writes, no restarts, no deploys, no migrations as part of this work
Status: not started. Nothing in this directive is implemented yet.

## Objective

Run the BLM executor against a headless Chromium on the stage box, prove the full
placement path end-to-end with receipts, and keep live money off until the soak passes.

## Requirements

Each requirement has one named test. A requirement is DONE only when its test passes
against the deployed stage commit.

### R1. Headless launcher unit

systemd user unit on stage running:

    chromium --headless=new --remote-debugging-port=9222 \
      --remote-allow-origins='*' --window-size=1920,1080 \
      --user-data-dir=/home/ubuntu/blm-exec-gx --password-store=basic \
      --no-first-run https://www.pokerbet.co.za/en/sports/live

No session restore.

TEST HD01_LAUNCHER — unit active; CDP `/json/version` 200 within 30 s; exactly one
browser process tree; no "profile appears to be in use" in the journal across 5 restarts.

### R2. One-time login harness (human in the loop)

`login.py` over CDP: if `session.detect_authenticated()` is true, exit 0 silently;
otherwise navigate to the sign-in page, fill the visible text/password fields, submit,
and read an SMS OTP from a masked terminal prompt. Credentials never pass through argv,
env, files or logs.

TEST HD02_LOGIN — on a fresh profile the prompt appears and, after manual entry,
`detect_authenticated()` is true and `read_account_id()` returns the account; on an
authenticated profile the script exits 0 with no prompt.

### R3. Adapter parity at 1920×1080

`read_account_id`, `read_balance`, market-block resolution, betslip, stake entry and
receipt read must all work headless. Explicit viewport set; the market row scrolled into
view before any click; no reliance on hover.

TEST HD03_ADAPTER — on 3 live fixtures the adapter returns account id and balance
non-None, resolves the Total market block, and reads the receipt element (present or
absent) headless.

### R4. Blocker classification

Detect and classify: `ODDS_CHANGED`, `SESSION_EXPIRED`, `DEPOSIT_REQUIRED`, `CONSENT`,
`MARKET_SUSPENDED`, `UNKNOWN_MODAL`. Refuse with the reason; never click through a
dialog to make it work.

TEST HD04_MODAL — a fixture that raises the odds-change dialog produces a refusal with
reason `ODDS_CHANGED` and no place click in the audit trail.

### R5. Receipt is the only proof of placement

PLACED only when a receipt/bet id is read. Otherwise SUBMITTED/UNCONFIRMED. No retry on
ambiguity — the execution-level blocks stay in force.

TEST HD05_RECEIPT — 20 consecutive dry-run attempts: every row has either a receipt or an
explicit non-placement reason; zero rows with status PLACED and `provider_ref` NULL.

### R6. Balance evidence around every attempt (record-only)

Capture `balance_before`, pin it to the execution, adjudicate after: drop ≥ stake →
`PLACED_EVIDENCE`; unchanged → `NOT_PLACED_EVIDENCE`. No retries, no status rewrite.

TEST HD06_BALANCE — a synthetic pair proves both labels; on real attempts every execution
has a `balance_before` and an evidence label.

### R7. Dry-run gate

`BETTING_DRY_RUN=1` is the default for the headless stage. Live money requires an explicit
enable plus the kill switch in the armed state.

TEST HD07_DRYRUN — with dry-run on, the ledger shows `WOULD_BET` only and BET HISTORY in
the book shows no new bets after 20 attempts.

### R8. Observability

Status surface reports `browser_mode=headless`, CDP liveness, seconds since last receipt,
and the last blocked reason; the dashboard shows a HEADLESS badge.

TEST HD08_STATUS — the endpoint returns `browser_mode=headless`; after a modal block the
dashboard shows that reason within one poll.

### R9. Bounded actions and recovery

Every CDP action ≤ 5 s; a dead transport reconnects within one pass; a killed browser must
not crash the server; one browser tab is used for execution.

TEST HD09_RECOVERY — `kill -9` the browser mid-pass: the next pass reconnects, the server
stays up, no orphan execution rows.

### R10. Anti-bot soak

30 minutes, 3 fixtures, full dry-run placements, no challenge and no silent failure. If a
challenge appears, fall back to headful-under-Xvfb and record the reason.

TEST HD10_SOAK — a 30-minute run with zero challenges and zero UNCONFIRMED rows, or a
written fallback decision with evidence.

## DO NOT

1. Do not run headless against the account while the prod actuator is running — one
   account, one actuator, no exceptions.
2. Do not type, print, log, commit or paste the password, OTP or profile contents
   anywhere, including the evidence pack.
3. Do not enable live money on stage before HD01–HD09 pass and HD10 completes.
4. Do not treat a click as placement; no PLACED without a receipt.
5. Do not retry SUBMITTED/ambiguous bets, and do not rewrite execution status.
6. Do not attempt to defeat a challenge, captcha or 2FA — stop and escalate.
7. Do not touch prod: no writes, restarts, deploys, migrations, config edits.
8. Do not change stake sizing, unit price, gate thresholds or the kill switch as part of
   this work.
9. Do not install packages outside the stage `.venv`; no system-wide pip.
10. Do not commit or push until the tests pass; land on a branch, never on the deploy
    branch, and never over another agent's uncommitted work.

## Evidence to hand back

Per-test PASS/FAIL with the command used and the raw output; ledger SQL extracts with row
counts for HD05/HD06; two headless screenshots (betslip before, receipt after); journal
extracts for HD01/HD09/HD10; and an explicit statement of which requirements were not
exercised and why.

## Stop conditions

No authenticated session obtainable headless; any challenge that cannot be cleared by the
operator; any divergence from prod's ledger semantics; any request that would require a
prod change. Stop, report, do not work around.

## Rollback

Revert to the headful launcher unit on stage and restore `BETTING_DRY_RUN=1`. The stage DBs
keep their `.pre-slice-*` backups. Nothing in prod is involved.
