#!/usr/bin/env bash
# Upload small manifest files (<2 GiB) from hardlink stage tree to S3 (af-south-1).
set -euo pipefail
export AWS_PROFILE=capetown
BUCKET=s3://blm-overflow-243047261878-afsouth1/migration-2026-12-21
WORK=/home/ubuntu/blm-migration-2026-12-21
REPO=/home/ubuntu/BLM
LOG=$WORK/logs/small_upload.log
mkdir -p "$WORK/logs" "$WORK/hashes" "$WORK/state"
log(){ printf '%s %s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$*" | tee -a "$LOG"; }

log "START small upload"
# 1. SHA-256 of each staged small file (for EC2 verification)
(cd "$WORK/stage" && find . -type f -print0 | sort -z | xargs -0 sha256sum) > "$WORK/hashes/small.sha256"
log "hashed $(wc -l < "$WORK/hashes/small.sha256") small files"
aws --region af-south-1 s3 cp "$WORK/hashes/small.sha256" "$BUCKET/meta/small.sha256" --only-show-errors
aws --region af-south-1 s3 cp "$REPO/docs/migration/BLM_MIGRATION_MANIFEST.csv" "$BUCKET/meta/BLM_MIGRATION_MANIFEST.csv" --only-show-errors
# 2. Sync tree to S3
aws --region af-south-1 s3 sync "$WORK/stage/" "$BUCKET/data/" --only-show-errors --no-progress
log "DONE small upload: $(aws --region af-south-1 s3 ls "$BUCKET/data/" --recursive --summarize 2>/dev/null | tail -2 | tr '\n' ' ')"
