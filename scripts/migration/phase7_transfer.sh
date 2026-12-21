#!/usr/bin/env bash
# PHASE 7.3 — resumable, checksum-verified transfer of the migration manifest.
#
# Usage:
#   phase7_transfer.sh small            # rsync all manifest rows < 2 GiB
#   phase7_transfer.sh large            # chunked zstd stream for rows >= 2 GiB
#   phase7_transfer.sh all
#
# Design:
#  * Files >= 2 GiB are sent as 1 GiB raw chunks. Each chunk is compressed
#    with zstd on the laptop and decompressed on EC2. The SHA-256 of every
#    raw chunk is computed on both sides and compared before the chunk is
#    accepted. Completed chunks are logged, so a rerun resumes in place.
#  * Everything else is sent with rsync -az --partial over SSH.
#  * Nothing is deleted on the source. Local disk free space is not used
#    beyond small state/log files.
#  * Secrets (.env) are sent to a 0600 file; their contents are never logged.
set -euo pipefail

REPO=/home/ubuntu/BLM
MANIFEST="${MANIFEST:-$REPO/docs/migration/BLM_MIGRATION_MANIFEST.csv}"
HOST="${REMOTE_HOST:-blm-stage-cpt}"
WORK=/home/ubuntu/blm-migration-2026-12-21
CHUNK_MB=1024
STREAM_LIMIT=$((2 * 1024 * 1024 * 1024))
SSH_OPTS=(-o BatchMode=yes -o ServerAliveInterval=30 -o ServerAliveCountMax=6)

mkdir -p "$WORK/logs" "$WORK/state" "$WORK/hashes"

log() { printf '%s %s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$*" | tee -a "$WORK/logs/transfer.log"; }

# Emit "size<TAB>source<TAB>destination" rows from the manifest.
rows() {
  python3 - "$MANIFEST" "$1" <<'PY'
import csv, sys
manifest, mode = sys.argv[1], sys.argv[2]
limit = 2 * 1024 * 1024 * 1024
with open(manifest, newline="") as f:
    for r in csv.DictReader(f):
        size = int(r["size_bytes"])
        big = size >= limit
        if (mode == "large" and big) or (mode == "small" and not big):
            print(f"{size}\t{r['source_path']}\t{r['destination_path']}")
PY
}

transfer_small() {
  local count=0
  while IFS=$'\t' read -r size src dst; do
    case "$src" in
      ~/*) local_path="/home/ubuntu/${src#\~/}" ;;
      /*)  local_path="$src" ;;
      *)   local_path="$REPO/$src" ;;
    esac
    if [ ! -f "$local_path" ]; then log "SKIP missing $local_path"; continue; fi
    log "rsync $src -> $dst ($size bytes)"
    ssh -n "${SSH_OPTS[@]}" "$HOST" "mkdir -p \"\$(dirname '$dst')\"" < /dev/null
    rsync -az --partial --no-owner --no-group \
      -e "ssh ${SSH_OPTS[*]}" "$local_path" "$HOST:$dst" < /dev/null
    if [ "$src" = ".env" ]; then
      ssh -n "${SSH_OPTS[@]}" "$HOST" "chmod 600 '$dst'" < /dev/null
    fi
    count=$((count+1))
  done < <(rows small)
  log "small transfer done: $count files"
}

transfer_one_large() {
  local src_abs="$1" dst="$2" size="$3"
  local name; name=$(basename "$src_abs")
  local part="$dst.part"
  local chunks_file="$WORK/state/${name}.chunks"
  local remote_tmp="/srv/blm/data/.migration-tmp"
  local nchunks=$(( (size + CHUNK_MB*1024*1024 - 1) / (CHUNK_MB*1024*1024) ))
  touch "$chunks_file"
  ssh -n "${SSH_OPTS[@]}" "$HOST" "mkdir -p \"\$(dirname '$dst')\" '$remote_tmp'" < /dev/null
  # Start/resume: keep an existing .part only if its recorded chunk log matches.
  if [ ! -s "$chunks_file" ]; then
    ssh -n "${SSH_OPTS[@]}" "$HOST" "rm -f '$part'" < /dev/null
  fi
  local done_upto=0
  if [ -s "$chunks_file" ]; then
    # Rebuild a verified partial file by replaying recorded chunks is expensive;
    # instead require the partial file to be exactly done_chunks*chunk bytes.
    local last_i; last_i=$(tail -1 "$chunks_file" | cut -f1)
    local expected_bytes=$(( (last_i + 1) * CHUNK_MB * 1024 * 1024 ))
    local remote_bytes
    remote_bytes=$(ssh -n "${SSH_OPTS[@]}" "$HOST" "stat -c %s '$part' 2>/dev/null || echo -1" < /dev/null)
    if [ "$remote_bytes" != "$expected_bytes" ] && [ "$expected_bytes" -gt "$size" ]; then
      true
    fi
    if [ "$remote_bytes" -ge 0 ] 2>/dev/null && [ "$last_i" -ge 0 ] && \
       { [ $(( (last_i + 1) * CHUNK_MB * 1024 * 1024 )) -le "$size" ] && [ "$remote_bytes" = "$(( (last_i + 1) * CHUNK_MB * 1024 * 1024 ))" ]; }; then
      done_upto=$((last_i + 1))
      log "resume $name from chunk $done_upto/$nchunks"
    else
      log "partial file mismatch for $name; restarting from chunk 0"
      ssh -n "${SSH_OPTS[@]}" "$HOST" "rm -f '$part'" < /dev/null
      : > "$chunks_file"
      done_upto=0
    fi
  fi
  local i=$done_upto
  while [ "$i" -lt "$nchunks" ]; do
    local skip=$(( i * CHUNK_MB ))
    local remain=$(( size - skip * 1024 * 1024 ))
    local count=$(( remain / (1024*1024) ))
    if [ $(( remain % (1024*1024) )) -ne 0 ]; then count=$((count+1)); fi
    local local_sha_file="$WORK/hashes/${name}.chunk${i}.sha"
    rm -f "$local_sha_file"
    local remote_out
    remote_out=$( \
      dd if="$src_abs" bs=1M skip="$skip" count="$count" status=none \
      | tee >(sha256sum | awk '{print $1}' > "$local_sha_file") \
      | zstd -2 -T2 -c \
      | ssh "${SSH_OPTS[@]}" "$HOST" "set -e; zstd -dc > '$remote_tmp/$name.chunk'; rsha=\$(sha256sum '$remote_tmp/$name.chunk' | awk '{print \$1}'); cat '$remote_tmp/$name.chunk' >> '$part'; rm -f '$remote_tmp/$name.chunk'; echo \"\$rsha\"" \
    )
    local local_sha
    for _ in 1 2 3 4 5 6 7 8 9 10; do
      [ -s "$local_sha_file" ] && break
      sleep 0.2
    done
    local_sha=$(cat "$local_sha_file" 2>/dev/null || true)
    if [ -z "$local_sha" ] || [ "$local_sha" != "$remote_out" ]; then
      log "CHECKSUM MISMATCH $name chunk $i local='$local_sha' remote='$remote_out' — aborting"
      return 1
    fi
    printf '%s\t%s\t%s\n' "$i" "$local_sha" "$(date -u +%Y-%m-%dT%H:%M:%SZ)" >> "$chunks_file"
    if [ $(( (i + 1) % 5 )) -eq 0 ] || [ "$i" -eq $((nchunks - 1)) ]; then
      log "chunk $((i+1))/$nchunks ok $name (${local_sha:0:12})"
    fi
    i=$((i + 1))
  done
  ssh -n "${SSH_OPTS[@]}" "$HOST" "mv '$part' '$dst'" < /dev/null
  local remote_bytes
  remote_bytes=$(ssh -n "${SSH_OPTS[@]}" "$HOST" "stat -c %s '$dst'" < /dev/null)
  if [ "$remote_bytes" != "$size" ]; then
    log "SIZE MISMATCH $name source=$size remote=$remote_bytes"
    return 1
  fi
  log "LARGE DONE $name -> $dst size=$remote_bytes chunks=$nchunks"
}

transfer_large() {
  while IFS=$'\t' read -r size src dst; do
    local src_abs="$REPO/$src"
    if [ ! -f "$src_abs" ]; then log "SKIP missing $src_abs"; continue; fi
    log "START large $src ($size bytes) -> $dst"
    transfer_one_large "$src_abs" "$dst" "$size"
  done < <(rows large)
}

case "${1:-all}" in
  small) transfer_small ;;
  large) transfer_large ;;
  all)   transfer_small; transfer_large ;;
  *) echo "usage: $0 {small|large|all}" >&2; exit 2 ;;
esac
