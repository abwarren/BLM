# Windows 11 install on attached SSD — 2026-12-21

**Scope:** set up Windows on the newly attached second SSD (`/dev/sdb`,
Samsung MZ7LN256HMJP 238.5 GiB, USB enclosure) for the user. The Ubuntu SSD
(`/dev/sda`) data and partitions were not touched.

## What was found

- `/dev/sdb` (GPT, disk GUID `56DBF5C0-4C6F-4805-9029-F9A9DD637A1A`):
  - `sdb1` 38.2 GiB exFAT `Ventoy` — contains `Windows11_English_x64.iso`
    (10 GiB) — **kept**
  - `sdb2` 32 MiB vfat `VTOYEFI` — **kept**
  - `sdb3` 16 MiB MSR, `sdb4` 199.4 GiB NTFS (PARTUUID
    `7efe6de1-0ef3-4b4d-b97d-8b0f6013884a`), `sdb5` 780 MiB WinRE — old failed
    install from 2026-12-18 (only 258 MB of `$Windows.~BT` + logs on sdb4).
- Previous install failure (from `$Windows.~BT/Sources/Panther/setuperr.log`):
  setup crashed with ACCESS_VIOLATION in `SetupPlatform.dll` while trying to
  open the offline hive `D:\WINDOWS\system32\config\SYSTEM` — the Windows
  image had never been applied to sdb4.
- `/boot/efi` (ESP on `sda2`, PARTUUID `1135e113-...`) already had the Windows
  Boot Manager files (`EFI/Microsoft/Boot/bootmgfw.efi`, `boot.stl`, `BCD`)
  from the earlier setup attempt. The BCD contains `winload.efi` entries and
  the sdb4 partition GUID.
- Firmware had two stale `Windows Boot Manager` entries (Boot0004, Boot0005)
  pointing at PARTUUIDs that no longer exist, and `BootOrder` was unset.

## What was done

1. Unmounted `sdb4`, quick-formatted it NTFS (`mkntfs -f -Q -L WINDOWS`,
   4096-byte clusters) — partition GUID unchanged, so the existing BCD still
   matches. Mounted with `ntfs-3g` at `/mnt/wintarget`.
2. Applied **Windows 11 Pro (image index 6)** from
   `/home/ubuntu/windows-installer-source.iso` (`sources/install.wim`) with
   `wimlib-imagex apply` — exit 0; 32,611 files / 13 GiB; 14 GiB used on
   `sdb4`. `Windows/System32/winload.efi` and `ntoskrnl.exe` present.
3. `sync` + unmount.
4. Firmware entries:
   - added `Boot000A "Windows Boot Manager"` → HD(2,GPT,sda2 ESP)
     `\EFI\Microsoft\Boot\bootmgfw.efi`
   - deleted stale `Boot0004` and `Boot0005`
   - set `BootOrder: 0000,000A,0003` (current Ubuntu boot path first, Windows
     second, Ubuntu UEFI fallback third).
5. Left Ventoy + ISO in place on `sdb1`/`sdb2`.

## Current layout

| Partition | Size | FS | Use |
|---|---:|---|---|
| sdb1 | 38.2 GiB | exFAT Ventoy | Windows 11 installer ISO (kept) |
| sdb2 | 32 MiB | vfat VTOYEFI | Ventoy EFI (kept) |
| sdb3 | 16 MiB | — | Microsoft reserved |
| sdb4 | 199.4 GiB | NTFS `WINDOWS` | **Windows 11 Pro installed** (14 GiB used) |
| sdb5 | 780 MiB | NTFS | old WinRE from failed attempt (untouched) |

## Not verified / notes

- **First boot was not tested** (no reboot performed; this laptop is the
  production BLM host). To start Windows: power on, press **F9** for the
  boot menu, pick **Windows Boot Manager** (or the Samsung/UEFI entry). Ubuntu
  stays the default via `BootOrder` entry 0000.
- First Windows start will run the normal OOBE questions (region, keyboard,
  network/Microsoft account, etc.) — not automated.
- Windows 11 hardware requirements (TPM 2.0/Secure Boot/CPU) were not checked
  because the image was applied offline; first boot may show the "system
  requirements not met" watermark. Activation depends on the embedded OEM key.
- If Windows does not boot, fallback: boot Ventoy and use the Windows 11 ISO
  installer normally (target the NTFS `WINDOWS` partition on the Samsung disk).
- `/home/ubuntu/windows-installer-source.iso` remains mounted read-only at
  `/tmp/winiso_ro`; unmount when not needed.
