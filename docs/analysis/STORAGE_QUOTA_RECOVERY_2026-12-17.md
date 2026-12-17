# Storage, quota and recovery cycle — 2026-12-17

**Phase:** Phase 1 — Infrastructure Readiness, execution cycle 3.
**Branch/commit:** `fix/persistence-drop-window-2026-11-23` (commit before this entry: `babdb7c`).

## 1. Production protection (Priority 1)

- No salvage archives written to `/mnt/blm-overflow`.
- No database vacuum or rebuild operations run.
- No backups or agent files deleted.
- Original malformed `blm_pokerbet.db` preserved (untouched).
- Disk usage inspected (read-only); no deletion performed.

## 2. Storage investigation (Priority 2)

### 2.1 Mount verification (Priority 2.6)

- `findmnt /mnt/blm-overflow`: not mounted (no output).
- `lsblk` (sda): no MOUNTPOINTS, no FSTYPE shown (fstab declares ext4, UUID 7d2a364b-982b-4b78-92bb-6a9673e02502).
- `df /mnt/blm-overflow`: resolves to `/dev/sdb3` (root, 99% full, 2.3 GB free) — confirms the overflow path currently points at the root filesystem, NOT the HDD.
- Conclusion: `/mnt/blm-overflow` is NOT backed by the HDD. Any write there lands on the full root disk.

### 2.2 HDD read test (Priority 2.3)

- `sudo dd if=/dev/sda of=/dev/null bs=512 count=1`: succeeded, 512 bytes in 5.39 s (0.1 kB/s). The drive responds but is extremely slow.
- `smartctl`: not installed; cannot install (disk full). SMART data unavailable.
- dmesg (earlier): repeated ATA bus errors (`Emask 0x10 (ATA bus error)`), hard reset link on ata1.
- Conclusion: HDD is readable but degraded and very slow; SMART unverified. Per directive, do NOT trust it until SMART + read tests establish condition. Do not use it as the salvage archive target.

### 2.3 HDD reseat/replace (Priority 2.2)

- Cannot be determined remotely. Hardware attention (reseat or replace) is an operator action. The HDD is a 1 TB ST1000DM010 (per fstab comment).

### 2.4 Alternative storage (Priority 2.4)

- New EC2 instance (once provisioned) will have a 250 GB encrypted gp3 data volume — candidate reliable archive target after provisioning.
- Production also has an unused 931 GB secondary drive (`/dev/sda`) but it is the failing HDD.
- Root filesystem has only 2.3 GB free.

### 2.5 Safe non-destructive reduction opportunities (Priority 1.4)

Identified (read-only; no deletion performed):

| Location | Size | Notes |
|---|---:|---|
| `/var/log` | 4.7 GB (journal 3.5 GB) | `journalctl --vacuum-size` could reclaim ~3 GB safely |
| `/tmp` | 2.1 GB | review contents; some may be active |
| `/var/cache/apt/archives` | 875 MB | `apt-get clean` safe to reclaim |
| `~/.cache/pip` | 56 KB | negligible |
| `/var/lib/snapd/cache` | 4 KB | negligible |

Total reclaimable (if authorized): ~6.7 GB. This would raise root free space from 2.3 GB to ~9 GB — still insufficient for the 60 GB salvage archive. Reliable external storage is still required.

### 2.6 At least 60 GB reliable archive capacity (Priority 2.5)

Not currently available locally. Requires either (a) a working HDD/SSD with ≥60 GB free, or (b) the new EC2 instance's 250 GB data volume (after provisioning). Do not proceed with the salvage rebuild until this is satisfied.

## 3. AWS quota (Priority 3)

- Request ID: `98f46ca161554b3baab81f7970a2b141cZKf18eM`.
- Status: CASE_OPENED (AWS reviewing; not yet approved).
- Desired: 48 vCPUs (from 16).
- No duplicate request submitted.
- m7i.4xlarge offering revalidated: available in af-south-1a, af-south-1b, af-south-1c (unchanged).
- Launch configuration (AMI ami-0752a16d5e2cc1bd9, key blm-cpt-ed25519, SG sg-0d1b90ed2c6131f06, profile blm-stage-s3-profile) unchanged and ready.

## 4. Provisioning (Priority 4)

Blocked on quota approval. No instance created. Staging and legacy Windows instances untouched.

## 5. Recovery and migration (Priority 5)

Blocked on provisioning + storage. Steps 1-8 not started. Local production machine retained as rollback (already the case). No cutover, no destructive recovery, no milestone completion.

## 6. Blockers summary

1. vCPU quota 16 → 48: CASE_OPENED (pending AWS).
2. Overflow HDD failing (ATA bus errors, 5.4 s/sector): do not trust; SMART unavailable.
3. Production disk 99% full; ~6.7 GB reclaimable but insufficient for 60 GB salvage.
4. No verified full-DB restore test.

## 7. Recommended next actions

- Wait for AWS quota approval, then provision m7i.4xlarge.
- Decide on HDD: replace/reseat (operator hardware action) or use the new instance's 250 GB data volume as the salvage archive target via network.
- If authorized, reclaim ~6.7 GB via journal vacuum + apt clean (still insufficient for salvage, but improves headroom).
- Do not run the salvage rebuild until reliable ≥60 GB archive space exists.
- No DeepSeek QA available; milestones remain AWAITING_QA.
EOF
echo created