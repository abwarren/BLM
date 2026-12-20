# Dual-boot audit (2026-12-20) — read-only, nothing changed

**Host:** HP EliteBook 820 G2, firmware in UEFI mode (`/sys/firmware/efi` exists)
**Requested:** audit both drives, list partitions, EFI boot entries and GRUB
config; do not format, resize, delete or recreate partitions; investigate the
Windows recovery error; propose a safe plan.
**Performed:** read-only commands only (`lsblk`, `efibootmgr -v`, `blkid`,
`findmnt`, `cat /etc/default/grub`, `os-prober`, `find /boot/efi`, `lsusb`).
**Nothing was changed. No partition, no boot entry, no GRUB file, no mount.**

---

## 1. Main finding — there is only one disk, and it is the USB SSD

| Fact | Evidence |
|---|---|
| Only one block device exists | `/proc/partitions` and `/sys/block` list `sda` and loop devices only |
| `sda` is connected by **USB** | `/dev/disk/by-path/pci-0000:00:14.0-usb-0:2:1.0-scsi-0:0:0:0 -> ../../sda` |
| It is a **JMicron USB enclosure** | `lsusb`: `152d:a581 JMicron Technology Corp. External` |
| Size | 250,059,096 blocks = **238.5 GiB** |

So Ubuntu is running from an **external USB SSD**. No internal drive is
visible to the kernel at this moment.

## 2. Partition map (the only disk)

| Partition | Size | Type | Label | PartUUID | Mount |
|---|---|---|---|---|---|
| `/dev/sda1` | 2 MiB | none | — | — | not mounted |
| `/dev/sda2` | 1 GiB | vfat FAT32 | `EFI` (PARTLABEL `ESP`) | `1135e113-4b0a-4528-bc3c-a4abb0dc02e1` | `/boot/efi` |
| `/dev/sda3` | 237.5 GiB | ext4 | `UBUNTU_ROOT` | `90ee6004-3b83-4f7f-9fdb-ee660ef3fe53` | `/` |

- `/dev/sda1` (2 MiB) has no filesystem. It is the usual small GPT gap /
  BIOS-boot placeholder, not a usable partition.
- **No NTFS or BitLocker partition exists anywhere on this disk**
  (`blkid | grep -i ntfs` → none). There is no Windows system partition on the
  SSD that is running this machine.
- ESP usage: 48 MiB used of 1022 MiB (5 % free used).

## 3. UEFI boot entries

`efibootmgr -v`, abbreviated:

| Entry | Name | Target | Exists now? |
|---|---|---|---|
| `Boot0000` | USB Hard Drive 1 - JMicron External | BBS device path (usb-sata) | yes — this is the current boot |
| `Boot0001/0002/0006/0007/0009` | Notebook Ethernet | BBS network paths | hardware, not OS |
| `Boot0003` | **Ubuntu** | `HD(2,GPT,1135e113…)/\EFI\ubuntu\shimx64.efi` | **yes** — matches `/dev/sda2` |
| `Boot0004` | Windows Boot Manager | `HD(1,GPT,70a3f5f9…)/\EFI\Microsoft\Boot\bootmgfw.efi` | **PARTUUID not present** |
| `Boot0005` | Windows Boot Manager | `HD(2,GPT,790ed8e2…)/\EFI\Microsoft\Boot\bootmgfw.efi` | **PARTUUID not present** |
| `Boot0008` | Notebook Hard Drive | BBS | hardware |

- `BootCurrent: 0000`, `Timeout: 0 seconds`, **`BootOrder: 0000` only**.
- The Ubuntu entry (`Boot0003`) **exists but is not in the boot order**. The
  machine boots because entry 0000 points at the USB disk.
- Both Windows entries point at EFI System Partitions whose PARTUUIDs are not
  attached to this machine. Their Windows system volumes are therefore missing.

## 4. EFI System Partition contents

```
/EFI/ubuntu/{shimx64.efi, grubx64.efi, mmx64.efi, grub.cfg, BOOTX64.CSV}
/EFI/BOOT/{BOOTX64.EFI, fbx64.efi, mmx64.efi, grubx64.efi, BOOTX64.CSV, grub.cfg}
/EFI/Microsoft/Boot/{BCD, BCD.LOG, BOOTSTAT.DAT, bootmgfw.efi, bootmgr.efi, Fonts/, …}
/EFI/Microsoft/Recovery
```

- `/EFI/Microsoft/Boot/BCD` was last written **2026-12-18 05:58**, and
  `BOOTSTAT.DAT` on 2026-12-09. Something tried to boot or repair Windows
  recently.
- `os-prober` reports: `/dev/sda2@/EFI/Microsoft/Boot/bootmgfw.efi:Windows Boot
  Manager:Windows:efi`.

## 5. Windows recovery error — explanation

The Windows **boot manager files live on this ESP**, but the **Windows system
partition does not exist on this disk**. That is the usual cause of the
"recovery" screen: `bootmgfw.efi` starts, reads its BCD store, and cannot find
the volume the BCD points to, so Windows enters recovery or fails to start.

Two supporting facts:

1. `Boot0004`/`Boot0005` reference PARTUUIDs `70a3f5f9…` and `790ed8e2…`. The
   ESP on this machine is `1135e113…`. Neither Windows entry points here.
2. `blkid` finds no NTFS volume on any attached device.

**This cannot be repaired from this disk.** The disk that holds the Windows
system volume is not attached. To investigate further, that disk must be
connected, and its partition GUID checked against `70a3f5f9…` / `790ed8e2…`.

Note: the copy of `bootmgfw.efi` and the `BCD` on this ESP are the leftovers of
an earlier install. They are not proof that Windows is installed on this SSD.

## 6. GRUB configuration

`/etc/default/grub` (active lines only):

```
GRUB_DEFAULT=0
GRUB_TIMEOUT_STYLE=hidden
GRUB_TIMEOUT=3
GRUB_CMDLINE_LINUX_DEFAULT="quiet splash"
GRUB_DISABLE_OS_PROBER is commented out (#GRUB_DISABLE_OS_PROBER=false)
```

`/boot/grub/grub.cfg` menu entries:

```
Ubuntu
  Advanced options for Ubuntu
Memory test (memtest86+x64.efi)
Memory test (memtest86+x64.efi, serial console)
```

- `GRUB_DEFAULT=0` already selects Ubuntu.
- `GRUB_TIMEOUT_STYLE=hidden` means the menu is not shown; GRUB boots Ubuntu
  after 3 s. This is already "Ubuntu first".
- **No Windows menu entry exists in `grub.cfg`.** Even though `os-prober` finds
  the Windows boot manager on the ESP, GRUB has no chain entry for it, so
  Windows is not selectable from the GRUB menu today.

## 7. Assessment against the requested goal

| Goal | State now |
|---|---|
| Ubuntu boots automatically | **Yes** — `GRUB_DEFAULT=0`, 3 s, hidden menu |
| Ubuntu is the default UEFI boot option | **No** — `BootOrder: 0000` names the USB device; Ubuntu entry `0003` is unused |
| Windows available as an option | **No** — no GRUB entry, and no Windows system partition is present |
| Both systems use UEFI | Ubuntu yes (UEFI). Windows cannot be checked: its volume is absent |
| Separate OS partitions | Ubuntu has its own ESP and root. Windows: unknown, not on this disk |
| Windows recovery error | **Explained**: BCD on this ESP points at a missing volume |

**The requested end state is only partly reachable today**, because the Windows
installation is not on this disk.

One open point that needs a test, not a guess: the firmware reports
`BootCurrent: 0000` (a BBS "USB Hard Drive" entry) while the running kernel is
in UEFI mode. That combination is unusual. The plan below tests it rather than
assuming which path works.

## 8. Proposed plan (NOT executed — needs approval)

### Step 1 — back up the firmware state (safe)

```
sudo efibootmgr -v > ~/boot-entries-before-2026-12-20.txt
sudo cp -a /boot/efi/EFI /home/ubuntu/efi-backup-2026-12-20
sudo cat /boot/grub/grub.cfg > ~/grub.cfg-before-2026-12-20.txt
```
Rollback for every later step is in this backup.

### Step 2 — make the Ubuntu UEFI entry the first boot option

```
sudo efibootmgr -o 0003,0000
sudo efibootmgr -v | head -3      # confirm BootOrder: 0003,0000
```

- Keeps `0000` (USB device) as the fallback. Does not delete any entry.
- **Risk:** if entry `0003` cannot start this disk, the machine falls back to
  `0000`. Do not remove `0000`.
- Rollback: `sudo efibootmgr -o 0000`.

### Step 3 — verify with one controlled reboot (needs approval)

After the reboot, check:
`sudo efibootmgr | head -2` → expect `BootCurrent: 0003`.

This is the only honest way to confirm the change. If `BootCurrent` stays
`0000`, the firmware is ignoring the UEFI entry and the USB path is the real
boot path.

### Step 4 — show the GRUB menu (optional, small)

Only if the user wants a visible menu:

```
sudo sed -i 's/^GRUB_TIMEOUT_STYLE=hidden/GRUB_TIMEOUT_STYLE=menu/' /etc/default/grub
sudo update-grub
```

Rollback: restore the line and run `update-grub` again.

### Step 5 — Windows (blocked)

1. Attach the disk that holds the Windows system volume.
2. Record its PARTUUID (`sudo blkid`) and compare it to `70a3f5f9…` /
   `790ed8e2…`.
3. Only then run `sudo os-prober` and add a GRUB Windows entry
   (`GRUB_DISABLE_OS_PROBER=false` + `update-grub`).
4. A Windows repair (`bootrec` / `bcdboot`) is a Windows-side action. It must
   not be attempted from Ubuntu.

## 9. What I did not do

- No partition was created, resized, formatted or deleted.
- No EFI boot entry was added, removed or reordered.
- No file in `/boot/efi` or `/etc/default/grub` was changed.
- No `update-grub` was run. No reboot. Nothing was mounted.

## 10. Question back to the operator

The audit cannot answer one thing: the plan assumed Windows is on the internal
drive. **No internal drive is attached now.** Confirm:

1. Where is the Windows installation — on an internal drive that is currently
   removed, or on another SSD?
2. Is the JMicron USB SSD the intended permanent system disk, or a temporary
   boot disk?

The answer changes the plan. If Windows stays on a disk that is not always
attached, a GRUB Windows entry will fail whenever that disk is absent.
