#!/usr/bin/env bash
# rebuild_pokerbet_vacuum.sh — remove the residual market_observations b-tree
# damage in blm_pokerbet.db by rewriting the whole database with VACUUM INTO,
# offline, inside the measured quiet window.
#
# WHY THIS EXISTS
# ---------------
# 2026-11-30: `PRAGMA integrity_check(market_observations)` on production
# reported one torn page —
#     *** in database main ***
#     Tree 31 page 9000448 cell 100: Rowid 10918483 out of order
# The two damaged *indexes* were rebuilt with REINDEX that morning and live
# reads/writes recovered (see analysis/market_obs_index_corruption_2026-11-30.md),
# but the interior table page itself is still malformed.  Do not patch a torn
# page in place: SQLite rebuilds a logically-consistent copy with
#     VACUUM INTO '<new file>'
# and that copy is the only trustworthy repair.  It also reclaims the 3.3 GiB
# freelist the production file has been carrying.
#
# WHY A QUIET WINDOW, AND WHEN
# ---------------------------
# VACUUM INTO has to read the live file while the collector and the server are
# writing it, and the swap at the end cannot preserve rows written between the
# snapshot and the rename.  So the rebuild is scheduled in the trough of the
# capture profile — measured 2026-11-30 over seven days of market_observations,
# rows per UTC hour: 23h = 18.3k, 00h = 25.2k, 21h = 26.5k vs 06h = 55.2k.
# 23:00-00:59 UTC (01:00-02:59 SAST) is the quietest two-hour stretch; the timer
# unit fires at 01:00 SAST.  The script refuses to run outside that window
# unless BLM_VACUUM_FORCE=1.
#
# WHY BOTH SERVICES STOP
# ----------------------
# The collector writes market/snapshot rows; the server process also writes
# (games.status, game_results via settle_worker/result_reconciler, predictions
# and prediction_scores via the scorecard).  A copy taken while either writes
# loses every row committed after the snapshot, so both stop before the vacuum
# and both come back after the swap.
#
# FAIL-SAFE CONTRACT
# ------------------
#   * the source file is never modified in place, and never deleted: it is
#     renamed aside as blm_pokerbet.db.pre-vacuum-<ts> and kept for forensics;
#   * the new copy must pass PRAGMA quick_check (whole file) AND cover every
#     market_observations row that exists at SWAP time (a census taken after
#     the copy is made — deletions during the vacuum must not reject a correct
#     copy, insertions must) before it is allowed to replace production;
#   * on any failure the old file is restored and both services are restarted;
#   * the collector and server are ALWAYS running when the script exits, on
#     every path including SIGINT/SIGTERM and unexpected failure;
#   * nothing here deletes production data or touches table rows.
#
# USAGE
# -----
#   scripts/rebuild_pokerbet_vacuum.sh --dry-run    # guards + plan, changes nothing
#   scripts/rebuild_pokerbet_vacuum.sh              # real run (timer uses this)
#
# Tunables (env): BLM_VACUUM_DB, BLM_VACUUM_QUIET_HOURS_UTC, BLM_VACUUM_FORCE,
# BLM_VACUUM_MIN_FREE_GB, BLM_VACUUM_MAX_SECS, BLM_VACUUM_SKIP_SERVICES (tests),
# BLM_VACUUM_LOG_DIR, BLM_VACUUM_MARKER.
set -uo pipefail

DB="${BLM_VACUUM_DB:-/home/ubuntu/BLM/blm_pokerbet.db}"
COLLECTOR_UNIT="${BLM_VACUUM_COLLECTOR_UNIT:-blm-collector.service}"
SERVER_UNIT="${BLM_VACUUM_SERVER_UNIT:-blm-server.service}"
SKIP_SERVICES="${BLM_VACUUM_SKIP_SERVICES:-0}"
FORCE="${BLM_VACUUM_FORCE:-0}"
QUIET_HOURS_UTC="${BLM_VACUUM_QUIET_HOURS_UTC:-23,0}"
MIN_FREE_GB="${BLM_VACUUM_MIN_FREE_GB:-40}"
MAX_SECS="${BLM_VACUUM_MAX_SECS:-5400}"
FRESHNESS_WAIT_S="${BLM_VACUUM_FRESHNESS_WAIT_S:-240}"
HEALTH_URL="${BLM_VACUUM_HEALTH_URL:-http://127.0.0.1:2262/healthz}"
# blm-data-guard restarts an ACTIVE collector whose capture looks stale.  It
# reads state, then acts, so it could re-start the collector in the seconds
# between our stop and the vacuum; pause it for the run.
GUARD_TIMER="${BLM_VACUUM_GUARD_TIMER:-blm-data-guard.timer}"
# blm-health-monitor probes the API and restarts the server when it is not
# answering.  While the units are stopped for the rebuild that probe fails by
# design, so the monitor would restart the server mid-run and put a live
# writer back on the file the vacuum is copying.  Pause it too.
HEALTH_UNIT="${BLM_VACUUM_HEALTH_UNIT:-blm-health-monitor.service}"
LOG_DIR="${BLM_VACUUM_LOG_DIR:-/home/ubuntu/BLM/analysis}"
MARKER="${BLM_VACUUM_MARKER:-/home/ubuntu/BLM/analysis/vacuum_rebuild.done}"
LOCK="/tmp/blm-vacuum-rebuild.lock"

DRY=""
[ "${1:-}" = "--dry-run" ] && DRY=1

TS="$(date -u +%Y%m%dT%H%M%SZ)"
NEW="$DB.vacuum-$TS"
OLD="$DB.pre-vacuum-$TS"
PREV_FILE="$OLD"
LOG="$LOG_DIR/vacuum_rebuild_$TS.log"
VERDICT="$LOG_DIR/vacuum_rebuild_last.json"
REBUILD_STARTED_AT="$(date -u +%FT%TZ)"
# journalctl --since with a bare local-looking string is ambiguous; an epoch is
# not.  A wrong window here could read yesterday's `malformed` lines and trigger
# a false rollback of a good rebuild.
REBUILD_EPOCH="$(date +%s)"

mkdir -p "$LOG_DIR"
: >>"$LOG" || { echo "cannot write $LOG" >&2; exit 1; }

log() { printf '%s %s\n' "$(date -u +%FT%TZ)" "$*" | tee -a "$LOG"; }

STARTED=$SECONDS
STOPPED=0
SWAPPED=0
DONE=0
GUARD_PAUSED=0
HEALTH_PAUSED=0

verdict() {  # verdict <status> <detail>
  local rows maxid size_after
  rows="$(db_scalar "$DB" "SELECT count(*) FROM market_observations" 2>/dev/null)"
  maxid="$(db_scalar "$DB" "SELECT ifnull(max(id),0) FROM market_observations" 2>/dev/null)"
  size_after="$(stat -c %s "$DB" 2>/dev/null || echo 0)"
  cat >"$VERDICT" <<JSON
{
  "status": "$1",
  "detail": "$2",
  "started_at": "$REBUILD_STARTED_AT",
  "finished_at": "$(date -u +%FT%TZ)",
  "elapsed_s": $((SECONDS - STARTED)),
  "db": "$DB",
  "previous_db": "${PREV_FILE:-$OLD}",
  "market_rows": ${rows:-null},
  "market_max_id": ${maxid:-null},
  "db_bytes_before": ${SRC_BYTES:-0},
  "db_bytes_after": ${size_after:-0},
  "quick_check": "${QC:-not-run}",
  "log": "$LOG"
}
JSON
}

db_scalar() {  # db_scalar <file> <sql>
  sqlite3 -readonly "$1" "$2" 2>>"$LOG"
}

is_active() {
  [ "$(systemctl --user show -p ActiveState --value "$1" 2>/dev/null)" = "active" ]
}

start_services() {
  [ "$SKIP_SERVICES" = 1 ] && return 0
  local rc=0
  if [ "$HEALTH_PAUSED" = 1 ]; then
    if systemctl --user start "$HEALTH_UNIT" >>"$LOG" 2>&1; then
      log "resumed $HEALTH_UNIT"
      HEALTH_PAUSED=0
    else
      log "WARNING: could not resume $HEALTH_UNIT"
    fi
  fi
  if [ "$GUARD_PAUSED" = 1 ]; then
    if systemctl --user start "$GUARD_TIMER" >>"$LOG" 2>&1; then
      log "resumed $GUARD_TIMER"
      GUARD_PAUSED=0
    fi
  fi
  if ! is_active "$COLLECTOR_UNIT"; then
    log "starting $COLLECTOR_UNIT"
    systemctl --user start "$COLLECTOR_UNIT" || rc=1
  fi
  if ! is_active "$SERVER_UNIT"; then
    log "starting $SERVER_UNIT"
    systemctl --user start "$SERVER_UNIT" || rc=1
  fi
  return "$rc"
}

stop_unit() {  # stop_unit <unit>
  [ "$SKIP_SERVICES" = 1 ] && return 0
  log "stopping $1"
  systemctl --user stop "$1" >>"$LOG" 2>&1 || return 1
  for _ in $(seq 1 60); do
    is_active "$1" || return 0
    sleep 1
  done
  return 1
}

rollback() {
  log "ROLLBACK: restoring $OLD -> $DB"
  [ "$SKIP_SERVICES" = 1 ] || systemctl --user stop "$SERVER_UNIT" "$COLLECTOR_UNIT" >>"$LOG" 2>&1
  if [ -f "$DB" ]; then
    mv -f "$DB" "$DB.rejected-$TS" || { log "ROLLBACK FAILED to move the new file aside"; return 1; }
    log "rejected copy kept at $DB.rejected-$TS"
  fi
  mv -f "$OLD" "$DB" || { log "ROLLBACK FAILED: $OLD is not back at $DB"; return 1; }
  rm -f "$DB-wal" "$DB-shm"
  PREV_FILE="$DB (restored from $OLD)"
  SWAPPED=0
  return 0
}

fail() {
  log "FAILED: $*"
  if [ "$SWAPPED" = 1 ]; then
    rollback || log "ROLLBACK INCOMPLETE — operator action required"
  fi
  start_services || log "ERROR: could not restart services — operator action required"
  verdict "failed" "$*"
  log "collector active: $(systemctl --user is-active "$COLLECTOR_UNIT" 2>/dev/null || echo n/a)"
  exit 1
}

on_exit() {  # always leave both services running, on every path
  local rc=$?
  if [ "$DONE" = 0 ]; then
    log "exiting without a committed rebuild (rc=$rc)"
    if [ "$SWAPPED" = 0 ] && [ -f "$NEW" ]; then
      log "discarding the partial copy $NEW"
      rm -f "$NEW" "$NEW-wal" "$NEW-shm" "$NEW-journal"
    fi
    start_services || log "ERROR: could not restart services on exit — operator action required"
  fi
  exit "$rc"
}

trap on_exit EXIT
trap 'log "interrupted"; exit 130' INT TERM

# --------------------------------------------------------------------------
# guards
# --------------------------------------------------------------------------
[ -f "$DB" ] || { log "no database at $DB"; exit 2; }

SRC_BYTES="$(stat -c %s "$DB")"
SRC_HUMAN="$(numfmt --to=iec --suffix=B "$SRC_BYTES" 2>/dev/null || echo "$SRC_BYTES bytes")"
FREE_GB="$(df -Pk "$(dirname "$DB")" | awk 'NR==2 {printf "%d", $4/1048576}')"

log "database: $DB ($SRC_HUMAN), free: ${FREE_GB}G, new copy: $NEW"
log "units: $COLLECTOR_UNIT + $SERVER_UNIT (skip_services=$SKIP_SERVICES)"

if [ -f "$MARKER" ]; then
  log "a committed rebuild already exists ($MARKER) — nothing to do"
  DONE=1
  exit 0
fi

exec 9>"$LOCK"
flock -n 9 || { log "another rebuild/fold holds $LOCK — aborting"; DONE=1; exit 3; }

HOUR_UTC="$(date -u +%-H)"
case ",$QUIET_HOURS_UTC," in
  *",$HOUR_UTC,"*) log "inside the quiet window (${QUIET_HOURS_UTC} UTC, now ${HOUR_UTC} UTC)" ;;
  *)
    if [ "$FORCE" != 1 ]; then
      log "outside the quiet window (now ${HOUR_UTC} UTC, window ${QUIET_HOURS_UTC} UTC); set BLM_VACUUM_FORCE=1 to override"
      DONE=1
      exit 4
    fi
    log "outside the quiet window but BLM_VACUUM_FORCE=1 — proceeding"
    ;;
esac

if [ "$FREE_GB" -lt "$MIN_FREE_GB" ]; then
  log "only ${FREE_GB}G free, need ${MIN_FREE_GB}G for the copy — aborting"
  DONE=1
  exit 5
fi

if [ -n "$DRY" ]; then
  log "DRY RUN: would stop both units, checkpoint, VACUUM INTO $NEW,"
  log "DRY RUN: gate on PRAGMA quick_check + swap-time census + row coverage, then swap and restart both units"
  DONE=1
  exit 0
fi

# --------------------------------------------------------------------------
# 1. quiesce both writers
# --------------------------------------------------------------------------
if [ "$SKIP_SERVICES" != 1 ] && systemctl --user cat "$GUARD_TIMER" >/dev/null 2>&1; then
  if systemctl --user stop "$GUARD_TIMER" >>"$LOG" 2>&1; then
    GUARD_PAUSED=1
    log "paused $GUARD_TIMER for the duration of the rebuild"
  else
    log "WARNING: could not pause $GUARD_TIMER"
  fi
fi
if [ "$SKIP_SERVICES" != 1 ] && systemctl --user cat "$HEALTH_UNIT" >/dev/null 2>&1; then
  if systemctl --user stop "$HEALTH_UNIT" >>"$LOG" 2>&1; then
    HEALTH_PAUSED=1
    log "paused $HEALTH_UNIT for the duration of the rebuild"
  else
    log "WARNING: could not pause $HEALTH_UNIT"
  fi
fi
stop_unit "$COLLECTOR_UNIT" || fail "could not stop $COLLECTOR_UNIT; nothing was changed"
STOPPED=1
stop_unit "$SERVER_UNIT" || fail "could not stop $SERVER_UNIT; nothing was changed"

# 2. fold the WAL into the main file, then drop the now-meaningless sidecars
#    busy=1 here means a connection survived the stop — refuse to vacuum a file
#    that a live writer is still touching.
# -cmd, not a second statement: PRAGMA busy_timeout prints its own value and
# would contaminate the captured checkpoint line.
CPT="$(sqlite3 -cmd "PRAGMA busy_timeout=5000" "$DB" "PRAGMA wal_checkpoint(TRUNCATE);" 2>>"$LOG" | tail -1)"
log "checkpoint: $CPT (0|<frames>|<frames> expected)"
case "$CPT" in
  ""|0\|*) ;;
  *) fail "WAL checkpoint reports a busy writer ($CPT) — refusing to rebuild" ;;
esac
rm -f "$DB-wal" "$DB-shm"

read -r SRC_ROWS SRC_MAX < <(sqlite3 -separator ' ' "$DB" \
  "SELECT count(*), ifnull(max(id),0) FROM market_observations;" 2>>"$LOG")
log "source market_observations: rows=$SRC_ROWS max(id)=$SRC_MAX"

# --------------------------------------------------------------------------
# 3. the rebuild
# --------------------------------------------------------------------------
log "VACUUM INTO $NEW (max ${MAX_SECS}s)"
if ! timeout "$MAX_SECS" sqlite3 "$DB" >>"$LOG" 2>&1 <<SQL
PRAGMA cache_size=-262144;
PRAGMA temp_store=FILE;
VACUUM INTO '$NEW';
SQL
then
  fail "VACUUM INTO failed or exceeded ${MAX_SECS}s"
fi

[ -f "$NEW" ] || fail "VACUUM INTO produced no file"
NEW_BYTES="$(stat -c %s "$NEW")"
log "copy written: $(numfmt --to=iec --suffix=B "$NEW_BYTES" 2>/dev/null || echo "$NEW_BYTES") in $((SECONDS - STARTED))s"

read -r NEW_ROWS NEW_MAX < <(sqlite3 -cmd ".timeout 15000" -separator ' ' \
  "$NEW" "SELECT count(*), ifnull(max(id),0) FROM market_observations;" 2>>"$LOG")
log "copy market_observations: rows=$NEW_ROWS max(id)=$NEW_MAX"

# 3b. the swap-time census.  `$SRC_ROWS` was taken before VACUUM INTO started
#     and a non-service process (a retention sweep, a fold) can delete rows
#     while the units are down — on 2026-12-01 the source read 1,777,802 at
#     snapshot time and 1,773,089 at swap time, so equality against the stale
#     census would have REJECTED a correct copy.  Compare against the source
#     as it is NOW, and gate on coverage rather than on equality: the copy must
#     contain every row that still exists, and may contain more (rows deleted
#     after the snapshot).
read -r GATE_ROWS GATE_MAX < <(sqlite3 -cmd ".timeout 15000" -separator ' ' \
  "$DB" \
  "SELECT count(*), ifnull(max(id),0) FROM market_observations;" 2>>"$LOG")
log "source at swap time: rows=$GATE_ROWS max(id)=$GATE_MAX (snapshot: rows=$SRC_ROWS max(id)=$SRC_MAX)"
[ "$GATE_MAX" -le "$SRC_MAX" ] || fail "the source gained rows during the vacuum (max $SRC_MAX -> $GATE_MAX): a writer survived the stop — refusing to swap"
[ "$NEW_MAX" -ge "$GATE_MAX" ] || fail "copy is behind the source: source max(id)=$GATE_MAX copy max(id)=$NEW_MAX"
[ "$NEW_ROWS" -ge "$GATE_ROWS" ] || fail "copy has fewer rows than the source: source=$GATE_ROWS copy=$NEW_ROWS"

# 3c. the real invariant, immune to deletions: no row that exists in the
#     source may be missing from the copy.  Read-only attach so a gate can
#     never write to production.
MISSING="$(timeout 900 sqlite3 -cmd ".timeout 15000" "$NEW" \
  2>>"$LOG" <<SQL | tail -1
ATTACH DATABASE 'file:$DB?mode=ro' AS src;
SELECT count(*) FROM src.market_observations s
  LEFT JOIN market_observations c ON c.id = s.id WHERE c.id IS NULL;
SQL
)"
log "source rows missing from the copy: ${MISSING:-<none reported>}"
case "${MISSING:-}" in
  0) ;;
  "") fail "could not verify row coverage of the copy (see $LOG)" ;;
  *)  fail "copy is missing $MISSING row(s) that still exist in the source — refusing to swap" ;;
esac

# --------------------------------------------------------------------------
# 4. integrity gate — the whole file, not just the repaired table
# --------------------------------------------------------------------------
log "PRAGMA quick_check on the copy"
QC="$(sqlite3 "$NEW" "PRAGMA quick_check;" 2>>"$LOG" | head -20)"
log "quick_check: $QC"
[ "$QC" = "ok" ] || fail "the copy failed quick_check — refusing to swap"

# --------------------------------------------------------------------------
# 5. swap (same filesystem: two renames)
# --------------------------------------------------------------------------
# the quick_check above was the last connection to the copy; its empty WAL
# sidecars belong to the temp name and must not be carried to the real one.
rm -f "$NEW-wal" "$NEW-shm" "$NEW-journal"

chown --reference="$DB" "$NEW" 2>>"$LOG"
chmod --reference="$DB" "$NEW" 2>>"$LOG"

mv -f "$DB" "$OLD" || fail "could not move the old database aside"
# From here the canonical path is empty: a failure must put OLD back.
SWAPPED=1
mv -f "$NEW" "$DB" || fail "could not move the rebuilt database into place"
log "swapped: $DB is the rebuilt copy; previous file kept at $OLD"

# --------------------------------------------------------------------------
# 6. bring production back and prove it is writing
# --------------------------------------------------------------------------
start_services || fail "services did not start after the swap"

if [ "$SKIP_SERVICES" = 1 ]; then
  DONE=1
  touch "$MARKER"
  verdict "ok" "dry services (test mode)"
  log "test mode: swap verified, services untouched"
  exit 0
fi

deadline=$((SECONDS + FRESHNESS_WAIT_S))
while [ "$SECONDS" -lt "$deadline" ]; do
  now_max="$(db_scalar "$DB" "SELECT ifnull(max(id),0) FROM market_observations")"
  if [ -n "$now_max" ] && [ "$now_max" -gt "${GATE_MAX:-$SRC_MAX}" ]; then
    log "new market row after swap: id=$now_max (was ${GATE_MAX:-$SRC_MAX})"
    break
  fi
  sleep 5
done

if [ -z "${now_max:-}" ] || [ "$now_max" -le "${GATE_MAX:-$SRC_MAX}" ]; then
  fail "no new market_observations row within ${FRESHNESS_WAIT_S}s of the swap"
fi

if journalctl --user -u "$COLLECTOR_UNIT" --since "@$REBUILD_EPOCH" --no-pager 2>/dev/null \
     | grep -q "database disk image is malformed"; then
  fail "collector logged 'database disk image is malformed' after the swap"
fi

if ! curl -fsS -m 5 -o /dev/null "$HEALTH_URL"; then
  log "WARNING: $HEALTH_URL did not answer yet (server still warming up?)"
fi

DONE=1
touch "$MARKER"
verdict "ok" "rebuilt and swapped"
log "done in $((SECONDS - STARTED))s; copy $NEW_BYTES bytes (was $SRC_BYTES)"
log "quick_check=ok; market rows $SRC_ROWS -> $(db_scalar "$DB" "SELECT count(*) FROM market_observations")"
log "previous file retained at $OLD"
exit 0
