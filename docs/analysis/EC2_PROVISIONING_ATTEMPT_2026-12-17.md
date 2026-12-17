# EC2 provisioning attempt — 2026-12-17

**Phase:** Phase 1 — Infrastructure Readiness, execution cycle 2.
**Branch/commit:** `fix/persistence-drop-window-2026-11-23` (commit before this entry: `d93ee07`).

## 1. Cost authorisation

Obtained from the operator: ~USD 779/month on-demand for m7i.4xlarge (16 vCPU, 64 GB) in af-south-1. Decision: provision on-demand.

## 2. Provisioning attempt

Command: `aws ec2 run-instances --region af-south-1 --profile capetown --image-id ami-0752a16d5e2cc1bd9 --instance-type m7i.4xlarge ...` (full command in EC2_UPGRADE_DISCOVERY_2026-12-17.md §10).

Result: FAILED — `VcpuLimitExceeded`. Account standard-instance vCPU quota is 16; currently used 10 (t3.2xlarge 8 + t3.medium 2); m7i.4xlarge requires 16.

## 3. Quota increase request

- Service: ec2, quota code L-1216C47A (Running On-Demand Standard (A, C, D, H, I, M, R, T, Z) instances).
- From 16 to 48 vCPUs.
- Request ID: `98f46ca161554b3baab81f7970a2b141cZKf18eM`.
- Status: PENDING (submitted 2026-12-17). Awaiting AWS approval.

No instance was created.

## 4. Steps 3 and 4 — satisfied

- Staging instance `i-0d6c4d01114f52bf4` left running.
- Legacy Windows instance `i-08829344dcbd17e0c` left running (not terminated).

## 5. Storage / headroom — new blocker

Production root is 99% full (2.3 GB free). The designated overflow HDD (`/dev/sda1`, 931 GB, fstab entry at /mnt/blm-overflow) is NOT mounted and fails to mount: dmesg shows repeated ATA bus errors (`Emask 0x10 (ATA bus error)`, hard reset link). The HDD is unreliable; `/mnt/blm-overflow` currently resolves to the root filesystem. Do not use it as the salvage archive target.

## 6. Salvage / backup — blocked

- Salvage scripts present: `scripts/salvage_pokerbet_db.py`, `scripts/rebuild_pokerbet_vacuum.sh` (hardened 2026-12-05).
- Backup inventory: `/home/ubuntu/blm-backups/` holds landing backups (Nov 2026); `candidate_finals.json` (229 KB) present.
- No verified full-DB restore test exists.
- Salvage needs ~60 GB of reliable archive space; the HDD is failing and root is full. Do not run the salvage rebuild until reliable archive space exists.

## 7. Steps 7-10

Depend on (a) quota approval + provisioning and (b) a storage fix. Not started.

## 8. Blockers summary

1. vCPU quota 16 → 48 pending AWS approval.
2. Overflow HDD failing (ATA bus errors) — cannot be used for salvage archive.
3. Production disk 99% full with no reliable overflow.

## 9. Recommended next actions

- Wait for AWS quota approval, then provision m7i.4xlarge using the ready-to-run command in EC2_UPGRADE_DISCOVERY_2026-12-17.md §10.
- Address the failing HDD (replace/reseat) or use the new instance's 250 GB data volume as the salvage archive target via network after provisioning.
- Do not run the salvage rebuild until reliable ≥60 GB archive space exists.
- Retain the local production machine as rollback (already the case).
EOF
echo created