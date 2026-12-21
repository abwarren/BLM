#!/usr/bin/env bash
# Restore migration payload from S3 to EC2 EBS (/srv/blm/data), verify SHA-256.
# Runs on blm-stage-cpt. Small files via s3 sync; large DBs via chunked zstd + sha256.
# Resumable: verified chunks already appended to the .part file are kept.
set -uo pipefail
export AWS_REGION=af-south-1
BUCKET=s3://blm-overflow-243047261878-afsouth1/migration-2026-12-21
DEST=/srv/blm/data
TMP=$DEST/.migration-tmp
LOG=/home/ubuntu/blm-restore-2026-12-21.log
mkdir -p "$TMP"
log(){ printf '%s %s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$*" | tee -a "$LOG"; }

# 1. Small files
log "START small sync"
aws s3 cp "$BUCKET/data/" "$DEST/" --recursive --only-show-errors --no-progress || { log "FAILED small sync"; exit 1; }
aws s3 cp "$BUCKET/meta/small.sha256" "$TMP/small.sha256" --only-show-errors
log "START small verify"
(cd "$DEST" && sha256sum -c "$TMP/small.sha256" > "$TMP/small.verify.log" 2>&1)
rc=$?
if [ $rc -ne 0 ]; then log "FAILED small verify (see $TMP/small.verify.log)"; grep -v ': OK$' "$TMP/small.verify.log" | head -20 | tee -a "$LOG"; exit 1; fi
log "DONE small sync+verify: $(wc -l < "$TMP/small.sha256") files OK"

# secrets file permission
[ -f "$DEST/config/blm.env" ] && chmod 600 "$DEST/config/blm.env"

# 2. Large DBs
restore_large() {
  local rel="$1" name exp part n k line sha file count cfile key got
  local -a counts=() psums=() rcs=()
  name=$(basename "$rel")
  exp="$TMP/$name.expected.sha256"
  aws s3 cp "$BUCKET/meta/$name.expected.sha256" "$exp" --only-show-errors || { log "FAILED missing expected hashes for $name"; return 1; }
  n=$(wc -l < "$exp")
  part="$DEST/$rel.part"
  mkdir -p "$(dirname "$DEST/$rel")"
  # Resume: find how many leading chunks are already fully appended and verified.
  # Only chunks that were verified before being appended are in $part, so the
  # partial file size must equal the prefix sum of the chunk byte counts.
  k=0
  if [ -f "$part" ]; then
    local psize; psize=$(stat -c %s "$part")
    local acc=0 idx=0
    while read -r sha file count; do
      acc=$(( acc + count ))
      if [ "$acc" -le "$psize" ]; then k=$((idx + 1)); else break; fi
      idx=$((idx + 1))
    done < "$exp"
    local expect=0 idx2=0
    while [ "$idx2" -lt "$k" ]; do
      count=$(sed -n "$((idx2 + 1))p" "$exp" | awk '{print $3}')
      expect=$(( expect + count )); idx2=$((idx2 + 1))
    done
    if [ "$expect" -ne "$psize" ]; then
      log "partial $name size $psize does not match prefix bytes $expect; restarting from chunk 0"
      : > "$part"; k=0
    else
      log "resume $name: keeping $k/$n verified chunks ($psize bytes)"
    fi
  else
    : > "$part"
  fi
  log "START large restore $name chunks=$((n - k)) remaining of $n -> $DEST/$rel"
  local lineno=0
  while read -r sha file count; do
    lineno=$((lineno + 1))
    if [ "$lineno" -le "$k" ]; then continue; fi
    key="$BUCKET/chunks/$rel/$file"
    cfile="$TMP/$file"
    aws s3 cp "$key" "$cfile" --only-show-errors || { log "FAILED download $file"; return 1; }
    rm -f "$TMP/c.sha"
    zstd -dc "$cfile" | tee >(sha256sum | awk '{print $1}' > "$TMP/c.sha") >> "$part"
    rcs=("${PIPESTATUS[@]}")
    local rc="${rcs[0]:-1}" rc2="${rcs[1]:-1}"
    for _ in 1 2 3 4 5 6 7 8 9 10 11 12 13 14 15 16 17 18 19 20 21 22 23 24 25 26 27 28 29 30; do [ -s "$TMP/c.sha" ] && break; sleep 0.3; done
    got=$(cat "$TMP/c.sha" 2>/dev/null || true); rm -f "$TMP/c.sha"
    if [ "$rc" -ne 0 ] || [ "$rc2" -ne 0 ] || [ "$got" != "$sha" ]; then
      log "FAILED chunk $file zstd_rc=$rc tee_rc=$rc2 got='$got' want='$sha'"; return 1
    fi
    rm -f "$cfile"
    log "chunk $lineno/$n ok $file"
  done < "$exp"
  mv "$part" "$DEST/$rel"
  local got_size; got_size=$(stat -c %s "$DEST/$rel")
  local want_size; want_size=$(awk '{s+=$3} END{print s}' "$exp")
  if [ "$got_size" != "$want_size" ]; then
    log "SIZE MISMATCH $name restored=$got_size expected=$want_size"; return 1
  fi
  log "DONE large restore $name -> $DEST/$rel size=$got_size"
}

MODE=${1:-all}
if [ "$MODE" = "small" ]; then log "SMALL DONE"; exit 0; fi
restore_large "live/blm_metrics_clean.db" || exit 1
restore_large "quarantine/pokerbet-2026-12-21/blm_pokerbet.db" || exit 1
# remove earlier partial attempt leftover (incomplete chunk from 2026-12-21 00:28) only if big restore is done
rm -f "$TMP/blm_metrics_clean.db.chunk"
log "ALL DONE"
