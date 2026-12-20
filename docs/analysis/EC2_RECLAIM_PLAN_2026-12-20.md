# Disk reclamation plan (2026-12-20) — read-only, nothing deleted

**Parent:** `docs/EC2_EXECUTION_AUDIT_2026-12-20.md`
**Addenda:** `EC2_EXECUTION_AUDIT_ADDENDUM1_2026-12-20.md`,
`EC2_EXECUTION_AUDIT_ADDENDUM2_2026-12-20.md`
**Host:** HP EliteBook 820 G2, `/dev/sda3` 233 G, **215 G used, 6.7 G free (97%)**
**Method:** `du -sh --apparent-size` per path, `snap list`, `VBoxManage list vms`,
`systemctl is-active waydroid-container`, `mount`, `losetup`. No file was
moved, truncated or deleted. No service was stopped.

This file is the operator plan. It lists exact paths, measured sizes, risk and
rollback. **Every command below is for the operator to run. None has been run.**

---

## 1. Why the target is ≈25–35 GB

Free space must reach roughly 30–40 GB before the torn `blm_pokerbet.db`
(61.6 G) can be rebuilt and re-backed-up (blocker B1/B3). The three tiers
below free a measured **16.7 GB (tier A)**, **16.9 GB (tier B)** and leave
**tier C untouched**. A+B = **33.6 GB**.

## 2. Tier A — low risk, safe to remove after the checks

| # | Path | Measured | What it is |
|---|---|---|---|
| A1 | `/home/ubuntu/snap/thunderbird/1346` | **14 G** | User data of the *previous* Thunderbird snap revision |
| A2 | `/home/ubuntu/.hermes/hermes-agent/.git/objects/pack/tmp_pack_*` (8 files) | **901 MB** | Stale temporary git packs left on 2026-08-22 |
| A3 | `/home/ubuntu/.hermes/state-snapshots/20261004-034936-pre-update` | **1007 MB** | One pre-update copy of the Hermes state, dated 2026-10-04 |
| A4 | `/home/ubuntu/tools/cad/FreeCAD_1.1.3.AppImage` | **783 MB** | One CAD application image |

### A1 — Thunderbird revision 1346

- Evidence it is superseded: `snap list thunderbird` shows **rev 1359
  current**; `/home/ubuntu/snap/thunderbird/1359` is also 14 G and holds the
  same folders at the same sizes (`INBOX` 5.578 G vs 5.558 G, `All Mail`
  5.529 G vs 5.528 G).
- Evidence nothing local is lost: all mail is IMAP
  (`.../wmpt5y9j.default/ImapMail/imap.gmail.com`). The local-folder tree
  `.../wmpt5y9j.default/Mail` is **3.1 KB** (empty).
- Risk: **LOW**. If snapd ever reverts to 1346, the profile is recreated and
  Gmail re-syncs it.
- Rollback: `snap revert thunderbird` re-creates the 1346 profile from the
  IMAP server. No local-only data exists to lose.
- Check first (read-only):
  `snap list thunderbird` must still show `1359` as current.
- Command (operator): `rm -rf /home/ubuntu/snap/thunderbird/1346`
- Keep: `/var/lib/snapd/snaps/thunderbird_1346.snap` (240 MB) — this is the
  snap package snapd still offers for revert. Removing it saves little.

### A2 — stale git temporary packs

- 8 files, all dated **2026-08-22**, names `tmp_pack_3BVpu5`, `_BI93kv`,
  `_P3tUxo`, `_RZuCu6`, `_iliLzM`, `_tNc05F`, `_ueST3S`, `_yFJYIz`.
  A pack named `tmp_pack_*` is an interrupted fetch, never a live pack.
- Risk: **LOW**. Git ignores these names.
- Rollback: none needed — `git gc` or a normal fetch rebuilds packs if one is
  ever missed.
- Check first: `git -C /home/ubuntu/.hermes/hermes-agent status` is not running
  a fetch.
- Command (operator):
  `rm -f /home/ubuntu/.hermes/hermes-agent/.git/objects/pack/tmp_pack_*`
- Follow-up: `git -C /home/ubuntu/.hermes/hermes-agent gc` if integrity is
  doubted (`git fsck` first).

### A3 — Hermes pre-update state snapshot

- One directory, dated 2026-10-04, `state.db` inside is 1.0 G. The live file
  `/home/ubuntu/.hermes/state.db` (4.0 G) is **in use and must not be touched**.
- Risk: **LOW**. This is a hedge from one upgrade 11 weeks ago.
- Rollback: none. The live state file is the authority.
- Command (operator):
  `rm -rf /home/ubuntu/.hermes/state-snapshots/20261004-034936-pre-update`

### A4 — FreeCAD AppImage

- One self-contained file, 783 MB, not owned by root, not open (`fuser` shows
  no holder).
- Risk: **LOW–MEDIUM**: it is a download, but the exact version may be hard to
  find again.
- Rollback: re-download FreeCAD 1.1.3, or move it to external media first.
- Command (operator):
  `mv /home/ubuntu/tools/cad/FreeCAD_1.1.3.AppImage /mnt/<external>/  # or: rm -f ...`

## 3. Tier B — medium risk, needs a network re-download or an archive copy

| # | Path | Measured | Risk reason |
|---|---|---|---|
| B1 | `/home/ubuntu/windows-installer-source.iso` | **10.0 G** | Not clearly re-downloadable |
| B2 | `/home/ubuntu/ventoy-backup-ubuntu-26.04.iso` | **2.8 G** | Named "backup" — purpose unclear |
| B3 | Ollama models `qwen2.5:7b` + `qwen2.5:0.5b` | **5.1 G** | Shared local LLM |
| B4 | `/home/ubuntu/.cache/huggingface` | **1.9 G** | Model cache, re-downloadable |
| B5 | `/home/ubuntu/MOSS-Transcribe-Diarize` + `/home/ubuntu/moss-env` | **3.5 G** | Speech model + its env |
| B6 | `/home/ubuntu/BLM_corrupt_backup` | **942 MB** | Evidence copy of a corrupt DB |

- **B1/B2 (ISOs)**: no loop device and no mount uses them (`losetup -a` shows
  only snap and Waydroid images). Risk is that they are the only copy.
  **Recommended action: move to external media, not delete.**
  `mv /home/ubuntu/windows-installer-source.iso /mnt/<external>/`
- **B3 (Ollama)**: `ollama list` shows `qwen2.5:7b` (4.7 G) and
  `qwen2.5:0.5b` (397 MB). The audit measured `qwen2.5:7b` at **0.79 tok/s**,
  so it is not usable for BLM work. The 1.75 G of CUDA libraries under
  `/usr/local/lib/ollama` stay — they are the service, not the models.
  Rollback: `ollama pull qwen2.5:7b` (needs network and ~5 G free).
  `ollama rm qwen2.5:7b qwen2.5:0.5b`
- **B4/B5 (ML caches)**: re-downloadable from Hugging Face. Confirm no live
  job uses them before removal (no process held them open on 2026-12-20).
- **B6**: this is a forensic copy of a corrupt database. **Do not delete
  without an operator decision** — it may be the only pre-corruption view.

## 4. Tier C — do not touch (in use or needs a proper export)

| Path | Measured | Why not |
|---|---|---|
| `/home/ubuntu/VirtualBox VMs/blm-brad` | **8.1 G** | Registered VM (`VBoxManage list vms` shows `blm-brad`); the `.vdi` (5.1 G) and a `.sav` snapshot (3.5 G) belong to it |
| `/var/lib/waydroid` + `/home/ubuntu/.local/share/waydroid` | **5.8 G + 3.3 G** | Service is `active` and `enabled`; `vendor.img` is mounted on `/dev/loop17` |
| `/home/ubuntu/.hermes/state.db` | **4.0 G** | Live state of the running Hermes agent (this is most of the "4.7 G `.hermes`" figure in addendum 2; only 1.0 G of it is a candidate — see A3) |
| `/home/ubuntu/blm-exec-gx`, `/home/ubuntu/.codex` | **1.3 G each** | Tool trees with unknown ownership |
| `/home/ubuntu/BLM` | **79 G** | Contains `blm_pokerbet.db` 61.6 G and `blm_metrics_clean.db` 15.6 G — production data, not reclaimable |

If the `blm-brad` VM is dead, the safe order is: `VBoxManage export blm-brad`
→ verify the export → `VBoxManage unregistervm blm-brad --delete` → delete the
directory. Never `rm -rf` a registered VM.

## 5. Operator procedure (blocked until authorised)

```
# 0. Record the starting point (read-only)
df -h / | tail -1
du -sh --apparent-size /home/ubuntu/snap/thunderbird/1346 \
  /home/ubuntu/.hermes/state-snapshots/20261004-034936-pre-update

# 1. Tier A only, one item at a time
snap list thunderbird                      # must show 1359 current
rm -rf /home/ubuntu/snap/thunderbird/1346
df -h / | tail -1                          # expect ~+14 G
rm -f /home/ubuntu/.hermes/hermes-agent/.git/objects/pack/tmp_pack_*
rm -rf /home/ubuntu/.hermes/state-snapshots/20261004-034936-pre-update
mv /home/ubuntu/tools/cad/FreeCAD_1.1.3.AppImage /mnt/<external>/   # or rm -f
df -h / | tail -1                          # expect ~23 G free

# 2. Tier B only after the above, and only per item
ollama rm qwen2.5:7b qwen2.5:0.5b
mv /home/ubuntu/windows-installer-source.iso /mnt/<external>/
df -h / | tail -1                          # expect ~30–33 G free
```

Do not run the whole block blindly. Measure after each item. Stop if
`df -h /` does not move — a path is then on another mount, and the plan must
be re-measured.

## 6. What this plan does not do

- It does not free space. Nothing was deleted.
- It does not touch any BLM database, `.db-wal`, `.db-shm`, service, unit file
  or timer.
- It does not remove the Thunderbird snap package, the Ollama service, the
  Waydroid service or the VirtualBox VM registration.
- It does not solve blocker B1 by itself: it gives the operator the measured
  choices. B3 (torn database rebuild) stays blocked until free space is
  actually raised.

## 7. Exact next action

Operator authorises tier A (item by item), then tier B. After free space is
verified at ≥30 G: take the verified backup of `blm_pokerbet.db` and
`blm_metrics_clean.db`, then the operator-gated service runbook
(`EC2_SERVICE_RECREATE_RUNBOOK_2026-12-20.md`), then the database rebuild.
