#!/usr/bin/env bash
# Upload the two large DB files (>=2 GiB) to S3 as 1 GiB raw chunks, zstd-compressed.
# Each chunk is streamed: dd -> tee(sha256) -> zstd -> aws s3 cp -. Resumable via state file.
set -uo pipefail
export AWS_PROFILE=capetown
BUCKET=s3://blm-overflow-243047261878-afsouth1/migration-2026-12-21
WORK=/home/ubuntu/blm-migration-2026-12-21
REPO=/home/ubuntu/BLM
LOG=$WORK/logs/large_upload.log
CHUNK=$((1024*1024*1024))
mkdir -p "$WORK/logs" "$WORK/hashes" "$WORK/state"
log(){ printf '%s %s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$*" | tee -a "$LOG"; }

upload_one() {
  local src="$1" rel="$2"
  local name size nchunks i skip count shafile key sha state exp tmp
  name=$(basename "$src"); size=$(stat -c %s "$src")
  nchunks=$(( (size + CHUNK - 1) / CHUNK ))
  state="$WORK/state/$name.s3state"
  touch "$state"
  log "START $name size=$size chunks=$nchunks rel=$rel"
  for ((i=0; i<nchunks; i++)); do
    if awk -F'\t' -v c="$i" '$1==c{f=1} END{exit !f}' "$state"; then continue; fi
    skip=$(( i * CHUNK ))
    count=$CHUNK
    if [ $((skip + count)) -gt "$size" ]; then count=$(( size - skip )); fi
    shafile="$WORK/hashes/$name.part$i.sha"
    key="$BUCKET/chunks/$rel/$name.part$(printf '%04d' "$i").zst"
    local attempt=1 ok=0
    while [ $attempt -le 3 ]; do
      rm -f "$shafile"
      dd if="$src" bs=1M iflag=skip_bytes,count_bytes skip="$skip" count="$count" status=none \
        | tee >(sha256sum | awk '{print $1}' > "$shafile") \
        | zstd -3 -T2 -c \
        | aws --region af-south-1 s3 cp - "$key" --only-show-errors
      local rc=$?
      for _ in 1 2 3 4 5 6 7 8 9 10; do [ -s "$shafile" ] && break; sleep 0.3; done
      sha=$(cat "$shafile" 2>/dev/null || true)
      if [ "$rc" -eq 0 ] && [ -n "$sha" ]; then ok=1; break; fi
      log "RETRY chunk $i attempt $attempt failed (rc=$rc)"
      attempt=$((attempt + 1)); sleep 5
    done
    if [ "$ok" -ne 1 ]; then log "FAILED chunk $i of $name"; return 1; fi
    printf '%s\t%s\t%s\t%s\n' "$i" "$sha" "$count" "$(date -u +%Y-%m-%dT%H:%M:%SZ)" >> "$state"
    # publish expected hashes list for EC2
    exp="$WORK/state/$name.expected.sha256"
    awk -v n="$name" -v r="$rel" '{printf "%s  %s.part%04d.zst  %s\n", $2, n, $1, $3}' "$state" > "$exp"
    aws --region af-south-1 s3 cp "$exp" "$BUCKET/meta/$name.expected.sha256" --only-show-errors
    log "chunk $((i+1))/$nchunks ok $name sha=${sha:0:12} raw=${count}"
  done
  log "DONE $name all $nchunks chunks"
}

upload_one "$REPO/blm_metrics_clean.db" "live/blm_metrics_clean.db" || exit 1
upload_one "$REPO/blm_pokerbet.db" "quarantine/pokerbet-2026-12-21/blm_pokerbet.db" || exit 1
log "DONE large upload"
