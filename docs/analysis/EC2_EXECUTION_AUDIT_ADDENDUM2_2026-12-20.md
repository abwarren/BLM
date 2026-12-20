# EC2 execution audit — addendum 2 (2026-12-20): disk attribution complete

**Parent:** `docs/EC2_EXECUTION_AUDIT_2026-12-20.md`
**Addendum 1:** `docs/analysis/EC2_EXECUTION_AUDIT_ADDENDUM1_2026-12-20.md`
**Branch:** `fix/persistence-drop-window-2026-11-23` (base `1ee69fd`)
**Method:** read-only `find /home/ubuntu /var /opt /usr /srv -xdev -type f -size +100M`,
started 05:18 SAST, finished 05:29:39 SAST. No file was changed or deleted.

## Result

**167.0 GB in 153 files ≥ 100 MB** (list: `/tmp/blm_disk_attribution_2026-12-20.txt`,
outside the repository). Root is 215 GB used, so the rest is: root-level swap
files (12 GB: `/swapfile` 4 GB + `/swapfile-blm` 8 GB, outside the scan roots),
files under 100 MB, and filesystem overhead.

Largest consumers:

| Size | Category / path |
|---|---|
| 61.6 GB | BLM `blm_pokerbet.db` |
| 15.6 GB | BLM `blm_metrics_clean.db` |
| **≈26 GB** | **Thunderbird mail profiles**, duplicated across two snap revisions (1359 and 1346): `INBOX` 5.2 GB ×2, `All` 5.1 GB ×2, `Sent` 1.3 GB ×2, `Important` 0.7 GB ×2, plus message dbs |
| 12.7 GB | Installer ISOs (`windows-installer-source.iso` 10.0, `ventoy-backup-ubuntu-26.04.iso` 2.7) |
| 8.1 GB | `VirtualBox` (two trees) |
| ≈7 GB | Ollama model blobs + bundled CUDA libraries (`/usr/local/lib/ollama`) |
| 4.7 GB | `.hermes` state + pre-update snapshot |
| 2.9 GB | Waydroid images |
| 1.7 GB | `MOSS-Transcribe-Diarize` model |
| 1.7 GB | Hugging Face cache blob |
| 0.8 GB | FreeCAD AppImage |
| 0.6 GB | two snapd gnome-46 snaps |

## Readings for the operator

- No single hidden file explains the gap. The space is other applications
  sharing this laptop's single 233 GB root filesystem (mail, VMs, ISOs,
  models, Waydroid), not the BLM repository.
- **Reclaim candidates (owner decision; none deleted):** duplicate Thunderbird
  profile from the older snap revision, old installer ISOs, one VirtualBox
  tree, `.hermes` pre-update snapshot. Together these are ≈25–35 GB and would
  raise free space from 6.7 GB to roughly 30–40 GB.
- BLM itself (`blm_pokerbet.db` + `blm_metrics_clean.db` + `blm_ts.db`) is
  ≈77.6 GB of the 215 GB used.

## Exact next action

Owner authorization to remove the listed reclaim candidates (or attach the
backup device), then: verified backup of the two main databases → repair the
torn `blm_pokerbet.db` → restore collector/server units.
