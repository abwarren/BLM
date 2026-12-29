# BLM — Secondary SSD Recovery Storage Audit

**Scope:** LOCAL ONLY. Discovery and safety verification (Phase 1–2). No formatting, no partition changes, no mount changes, no fstab changes, no production changes, no DB writes, no collector restart, no executor changes, no EC2 changes.

**Date:** 2026-12-29.

## 1. Discovery output

### lsblk (disks only)

- `/dev/sda` — 238.5 GB, model `PCIe`, serial `DD0000000000006C`, type disk.
  - `sda1` 2M BIOS boot
  - `sda2` 1G vfat → `/boot/efi`
  - `sda3` 237.5G ext4 → `/` (OS root)
- `/dev/sdb` — 238.5 GB, model `SAMSUNG MZ7LN256HMJP-000H1`, serial `S2Y9NB0J201252`, type disk.
  - `sdb1` 512M vfat (EFI System)
  - `sdb3` 16M Microsoft reserved
  - `sdb4` 199.4G ntfs → `/media/ubuntu/WINDOWS1` (mounted, rw)
  - `sdb5` 780M ntfs (Windows recovery environment)

### sudo blkid

- `/dev/sda3` ext4, label `UBUNTU_ROOT`, UUID `b8ebaccc-ffff-4750-936b-5a0f12ce7c34`.
- `/dev/sdb1` vfat, label `SYSTEM`.
- `/dev/sdb4` ntfs, label `WINDOWS`, UUID `42A693A37D356112`.
- `/dev/sdb5` ntfs, no label.

### df -hT

- `/dev/sda3` ext4: 233G total, 208G used, 14G available (95% used). This is the primary OS disk and is the current storage blocker (14 GB free < 80 GB required).
- `/dev/sdb4` ntfs3: 200G total, 14G used, 186G available (7% used). Mounted at `/media/ubuntu/WINDOWS1`.

### findmnt

- `/` → `/dev/sda3` ext4 rw,noatime.
- `/media/ubuntu/WINDOWS1` → `/dev/sdb4` ntfs3 rw,nosuid,nodev,relatime,uid=1000,gid=1000.

### sudo fdisk -l

- `/dev/sda`: GPT, 238.47 GiB, model `PCIe`. Partitions: sda1 (BIOS boot), sda2 (EFI), sda3 (Linux filesystem, 237.5G).
- `/dev/sdb`: GPT, 238.47 GiB, model `External`. Partitions: sdb1 (EFI System 512M), sdb3 (Microsoft reserved 16M), sdb4 (Microsoft basic data 199.4G, ntfs), sdb5 (Windows recovery 780M).
- Note: fdisk reports `GPT PMBR size mismatch (500118191 != 500118190) will be corrected by write.` This is a non-destructive observation only; no write was performed.

### sudo smartctl --scan

- `/dev/sdb` detected as SAT (ATA device). No other disk reported by scan.

### sudo smartctl -a -d sat /dev/sdb

- Model: SAMSUNG MZ7LN256HMJP-000H1
- Serial: S2Y9NB0J201252
- Capacity: 256,060,514,304 bytes (256 GB)
- Form factor: 2.5 inches; Solid State Device
- Firmware: MAV01H3Q
- SATA: 3.2, 6.0 Gb/s (current 1.5 Gb/s)
- SMART overall-health: PASSED
- Power-on hours: 19,534
- Power cycle count: 3,422
- Wear leveling count: 459 (value 64/100, threshold 5)
- Reallocated sector count: 0
- Uncorrectable error count: 0
- Offline uncorrectable: 0
- CRC error count: 3,268
- Total LBAs written: 5,719,558
- Total LBAs read: 41,503,539
- No errors logged in SMART error log.
- Self-tests: most completed without error; two short offline tests aborted by host at 80% (non-fatal, host-initiated).
- Selective self-test read scan completed without error.

### Primary disk health

- `/dev/sda` is behind a USB bridge (`0x152d:0xa581`); smartctl could not identify it without a device-type hint. No SMART data collected for the primary disk. No production change made.

## 2. Safety verification

### Primary OS disk

- `/dev/sda` (238.5 GB, model `PCIe`, serial `DD0000000000006C`).
- Holds the OS root (`/` on `/dev/sda3`) and EFI (`/dev/sda2`).
- 14 GB free. This is the production OS disk. Do not modify.

### Existing database disk

- The BLM databases (`blm_metrics_clean.db`, `blm_pokerbet.db` 66 GB) reside on the primary OS disk (`/dev/sda3`, mounted at `/`). No separate database disk exists.

### Secondary SSD

- `/dev/sdb` (238.5 GB, SAMSUNG MZ7LN256HMJP-000H1, serial S2Y9NB0J201252).
- This is the only candidate secondary storage device.

### Existing partitions and data on /dev/sdb

- `sdb1` 512M vfat — EFI System Partition.
- `sdb3` 16M — Microsoft reserved partition.
- `sdb4` 199.4G ntfs — labeled `WINDOWS`, mounted at `/media/ubuntu/WINDOWS1`, 14G used, 186G free.
- `sdb5` 780M ntfs — Windows recovery environment.

The secondary SSD contains a Windows installation with user data. It is not empty. It is currently mounted read-write.

### SMART health

- Overall: PASSED.
- No reallocated sectors, no uncorrectable errors, no offline uncorrectable errors.
- CRC error count: 3,268 (likely cable/interface related; monitor).
- Wear leveling count: 459 (moderate wear, value 64/100, above threshold 5).
- Power-on hours: 19,534 (~2.2 years continuous).
- Two short self-tests aborted by host (non-fatal).

## 3. STOP — approval required before any destructive action

The secondary SSD (`/dev/sdb`) is occupied by a Windows installation with data. Formatting or repartitioning it would destroy that data. **No formatting, partitioning, mounting, or fstab change has been performed.**

To use it for BLM recovery storage, one of the following is required:

1. Explicit operator approval to wipe `/dev/sdb` (all partitions and data) and repurpose it as recovery storage, OR
2. A different, empty storage device.

## 4. Recovery readiness (informational, no action taken)

- Raw database size: `blm_pokerbet.db` = 66 GB.
- Required recovery capacity: at least 80 GB (per directive).
- `/dev/sdb` total capacity: 256 GB — sufficient if cleared.
- Current free space on primary OS disk: 14 GB — insufficient.
- Current free space on `/dev/sdb4` (Windows partition): 186 GB — sufficient but occupied by Windows data.

No checksums recorded, no copy performed, no repair attempted. All per Phase 5 restrictions.

## 5. Formatting authorised and completed (2026-12-29)

Operator explicitly approved wiping `/dev/sdb`. Executed:

1. Identity re-verified: model `SAMSUNG MZ7LN256HMJP-000H1`, serial `S2Y9NB0J201252`, capacity 256,060,514,304 bytes. Not the OS disk (`/dev/sda` untouched).
2. Processes using partitions: only kernel mount of `/media/ubuntu/WINDOWS1`; no user processes. Unmounted successfully.
3. CRC investigation: SMART attribute 199 = 3,268 CRC errors; attribute 5/198 = 0 reallocated/uncorrectable; no pending sectors. SMART short self-test completed without error. One historical I/O error logged at sector 80312320 (start of old Windows partition) — no new uncorrectable/pending sectors, so formatting proceeded per directive.
4. Erase + format: `sgdisk --zap-all /dev/sdb`; `parted mklabel gpt mkpart primary ext4 0% 100%`; `mkfs.ext4 -L BLM_RECOVERY /dev/sdb1`. `/dev/sda` untouched.
5. Mount: `/mnt/blm-recovery` on `/dev/sdb1` (ext4, rw, noatime). Ownership set to ubuntu:ubuntu. Read/write test passed.
6. Persistence: `/etc/fstab` line added: `UUID=ad84b8ef-8491-433b-980a-1e20f2810c1e /mnt/blm-recovery ext4 defaults,noatime 0 2`. `systemctl daemon-reload` run. `findmnt --verify` reports no error for this entry.

### Final state

- Filesystem: ext4 (label BLM_RECOVERY)
- Device: /dev/sdb1 (UUID ad84b8ef-8491-433b-980a-1e20f2810c1e)
- Total size: 234 GB
- Used: 28 KB
- Available: 222 GB
- Mount: /mnt/blm-recovery (rw, noatime)
- SMART health: PASSED
- Read/write: OK

### Recovery readiness

- Raw DB (`blm_pokerbet.db`) is 66 GB on the primary OS disk.
- Recovery SSD has 222 GB free — exceeds the 80 GB minimum.
- No database copy, repair, or salvage performed yet. Separate approval required before any DB operation.
- Original raw DB preserved in place; work only on a separate copy.

## Git State
Branch: fix/persistence-drop-window-2026-11-23
Commit: (this commit)
Remote: git@github.com:abwarren/BLM.git
Push status: pending
Working tree: other agents' files untouched
Next agent should start from: docs/analysis/BLM_SECONDARY_SSD_RECOVERY_STORAGE_AUDIT.md


## Git State
Branch: fix/persistence-drop-window-2026-11-23
Commit: cb6079d
Remote: git@github.com:abwarren/BLM.git
Push status: VERIFIED
Working tree: other agents' files untouched
Next agent should start from: docs/analysis/BLM_SECONDARY_SSD_RECOVERY_STORAGE_AUDIT.md
"""