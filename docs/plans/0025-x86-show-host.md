# Plan 0025 — OptiPlex 7040 as the show machine (x86 host)

- **Spec:** ../specs/0025-x86-show-host.md
- **Base:** main @ 48116ab
- **Verification (whole item):** `.venv/bin/ruff check . && .venv/bin/pytest`, plus the hardware qualification (T3)

## Approach
Reuse the existing Ubuntu Server 24.04 x86 path (`deploy/install.sh` platform `ubuntu`, `docs/guides/pi-setup.md` "Ubuntu Server"). Intel is already detected as the `high` profile (`visualz/render/__init__.py:25`), and camera discovery already lists every UVC device (`visualz/camera/__init__.py:18`). So the remaining work is:
- an operator guide for the 7040, with only the installer fixes that the guide's own dry run proves are needed
- the recorder accepting an internal recordings filesystem, as well as USB
- a hardware qualification run

**Internal recordings filesystem contract.** T1 documents it and T2 consumes it:
- ext4 on a whole second SATA drive (250 GB SSD recommended, or the 500 GB 7200 rpm HDD), label `VZREC`. The OS boots from the 128 GB M.2 NVMe
- mounted at `/srv/visualz-recordings` through an `/etc/fstab` entry by `UUID=` with `nofail`
- owned by `visualz:visualz`, mode `0750`

The recorder pins that filesystem by UUID, exactly as it pins a USB drive today.

## Tasks

### T1 — x86 setup guide and installer fixes
- **Depends on:** —
- **Route:** implement (default)
- **Owns:** `docs/guides/x86-setup.md` (new), `docs/guides/pi-setup.md` (only the "Ubuntu Server" section and a link to the new guide), `deploy/install.sh`, `deploy/test_install_x86.py` (new, only if `install.sh` changes)
- **May read:** anything
- **Acceptance:**
  - Spec AC7, for every section except recorder internal storage behaviour. It documents creating the `VZREC` partition and mount, and leaves recorder configuration to a placeholder that T2 fills.
  - Spec AC9.
  - The `install.sh` Ubuntu branch accepts 24.04 LTS amd64 unchanged, and Pi branch behaviour doesn't change.
- **Verify:** `.venv/bin/ruff check . && .venv/bin/pytest`
- **Notes / gotchas:**
  - Hostname `videopc`, set in the Ubuntu installer and documented.
  - BIOS (Dell F2 setup): AC Recovery = Power On, Deep Sleep off, UEFI boot, SATA AHCI.
  - Disks: the OS on the 128 GB M.2 2230 NVMe, using the whole disk (EFI + root). `VZREC` is the whole second SATA drive (SSD or HDD). The 7040's M.2 slot expects a 2280 card, so a 2230 card needs a 2230-to-2280 extender or standoff. NVMe boot needs UEFI mode and current Dell BIOS.
  - The display may be on DisplayPort, so connector names are DP-1, DP-2 or HDMI-A-1. Check `/sys/class/drm/*/status`.
  - No desktop, no display manager, no Xvfb.
  - Write in plain steps for a first-time Ubuntu Server user.
  - Only change `install.sh` for a concrete defect found while writing the guide (for example, a package missing on 24.04). Name the defect in the return handoff.

### T2 — Recorder internal storage target
- **Depends on:** item 0003 merged. It changes the same recorder files, and 0003 is in changes-requested.
- **Route:** implement (default)
- **Owns:** `visualz/recorder/**`, `deploy/recorder-install.sh`, `deploy/visualz-recorder.service`, `deploy/test_recorder_install.py`, `tests/recorder/**`, `web/recorder/**`, `tests/web/recorder/**`, `docs/guides/recording.md`, the recorder placeholder in `docs/guides/x86-setup.md`
- **Acceptance:** the software parts of spec AC5. The default target is the `VZREC` filesystem when present, with USB still selectable. It keeps the same safety checks (a real mount, UUID pin, no recreating the mount path). Tests cover internal, USB, and a rejected non-USB, non-`VZREC` filesystem. Pi behaviour is unchanged.
- **Verify:** `.venv/bin/ruff check . && .venv/bin/pytest`
- **Notes / gotchas:** `visualz/recorder/drives.py:35` is the USB-only check. Don't weaken it into "any filesystem". Allow exactly USB or the filesystem whose label is `VZREC`.

### T3 — Hardware qualification on the 7040
- **Depends on:** T1 and T2 merged
- **Route:** the human on the device, with the lead over SSH. No implementer.
- **Acceptance:** spec AC1–AC6 and AC8. The record is committed as `docs/guides/x86-qualification.md`.

## Merge order
T1 → (0003) → T2 → T3

## Risks
- 0003's recorder fix round is waiting on the human, so T2 can't start until it's resolved. T1 and the install of Visualz itself (AC1–AC4, AC6) don't depend on it.
- DisplayPort-only projector cabling: use the 7040's HDMI port, or a passive DP-to-HDMI adapter.
