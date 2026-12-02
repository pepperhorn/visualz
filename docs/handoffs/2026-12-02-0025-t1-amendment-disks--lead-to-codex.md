# Handoff: 0025-t1 — amendment: disk layout (lead → codex)

- **Date:** 2026-12-02
- **Type:** dispatch (amendment to `2026-12-02-0025-t1-x86-setup-guide--lead-to-codex.md`)
- **Ledger:** 0025 · **Spec:** docs/specs/0025-x86-show-host.md (Decisions 3, amended) · **Plan:** docs/plans/0025-x86-show-host.md (T1)
- **Status:** closed

## Change
This replaces the original handoff's partitioning bullet. Everything else in that handoff stands.
- **OS:** the 128 GB Toshiba KBG40ZNS128G NVMe, M.2 **2230**, in the 7040's M.2 slot. The Ubuntu installer uses the whole disk (EFI + ext4 root). Document these steps:
  1. The slot is sized for 2280 cards, so fit a 2230-to-2280 extender or standoff.
  2. Update the Dell BIOS before installing.
  3. Set UEFI boot with AHCI, and make the NVMe the first boot device.
- **Recordings (`VZREC`):** a whole second SATA drive, either the 250 GB SSD (recommended on stage, because it has no moving parts) or the 500 GB 7200 rpm HDD. Format it ext4 with label `VZREC`, with one partition spanning the disk, and mount it as the plan's contract says (`/srv/visualz-recordings`, fstab `UUID=`, `nofail`, `visualz:visualz` 0750). Give exact commands that identify the disk by model or serial (`lsblk -o NAME,MODEL,SERIAL,SIZE`), and warn about formatting the wrong disk.
