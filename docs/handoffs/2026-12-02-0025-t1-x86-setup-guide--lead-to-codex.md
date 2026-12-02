# Handoff: 0025-t1 — x86 setup guide and installer fixes (lead → codex)

- **Date:** 2026-12-02
- **Type:** dispatch
- **Ledger:** 0025 · **Spec:** docs/specs/0025-x86-show-host.md · **Plan:** docs/plans/0025-x86-show-host.md (task T1)
- **Branch:** orch/0025-t1-x86-setup-guide · **Worktree:** created by T3
- **PR:** —
- **Base commit:** 48116ab
- **Port (if running a server):** 5451
- **Status:** closed

## Goal
A first-time operator can take the Dell OptiPlex 7040 SFF (Core i7, 8 GB, 250 GB SSD) from bare metal to Visualz on the projector by following `docs/guides/x86-setup.md`. That covers BIOS settings, the Ubuntu Server 24.04 LTS install with hostname `videopc`, SSD partitioning including the `VZREC` recordings filesystem, running `deploy/install.sh`, connector and mode checks, and the verification checklist. Change `deploy/install.sh` only for a concrete defect on 24.04 amd64.

## Context you need
- Spec: `docs/specs/0025-x86-show-host.md` (goals G1, G5; AC7, AC9; Decisions).
- Plan: `docs/plans/0025-x86-show-host.md`, T1 and the "Internal recordings filesystem contract".
- Existing x86 path: `deploy/install.sh` (platform `ubuntu`) and `docs/guides/pi-setup.md` "Ubuntu Server" and "Verify after reboot". Reuse them. Link to them rather than copying.
- Profile detection: `visualz/render/__init__.py:25` already maps Intel to `high`.

## Scope
- **In:**
  - The new guide, with BIOS settings (Dell F2: AC Recovery = Power On, Deep Sleep off, UEFI, AHCI).
  - The Ubuntu install options: minimal, OpenSSH, no desktop, hostname `videopc`.
  - Partitioning: EFI, root ≈ 40 GB ext4, and the rest as ext4 labelled `VZREC`, mounted at `/srv/visualz-recordings` through fstab `UUID=` with `nofail`, owned `visualz:visualz` mode 0750 after Visualz is installed. Include the alternative of `VZREC` on an optional 500 GB 7200 rpm HDD.
  - Enabling `universe`, running the installer, and DP vs HDMI connector names (`/sys/class/drm/*/status`).
  - Two UVC camera checks (`v4l2-ctl --list-devices`), and the qualification checklist.
  - A short pointer from `pi-setup.md` to the new guide.
- **Out:**
  - Recorder configuration for internal storage. That's T2: leave a clearly marked placeholder section.
  - OBS, DMX, and any change to visualz Python code.
- **Files you own:** `docs/guides/x86-setup.md`, `docs/guides/pi-setup.md` (Ubuntu Server section plus the link only), `deploy/install.sh`, `deploy/test_install_x86.py` (new, only if `install.sh` changes), and your own handoff files for 0025-t1.
- **Do not touch:** `deploy/recorder-install.sh`, `visualz/**`, `web/**`, the ledger.

## Acceptance criteria
- [ ] The guide covers every step above in plain numbered steps, with exact commands, for someone who has never installed Ubuntu Server.
- [ ] The `VZREC` partition and mount match the plan's contract exactly: label, path, `UUID=` fstab entry with `nofail`, ownership and mode.
- [ ] The recorder section is a placeholder that names T2.
- [ ] Any `install.sh` change fixes a named defect, has a test in `deploy/test_install_x86.py`, and leaves the Pi branch unchanged.
- [ ] `.venv/bin/ruff check . && .venv/bin/pytest` pass.

## Verify with
```bash
.venv/bin/ruff check . && .venv/bin/pytest
git diff --stat main...HEAD
```

## Known gotchas / decisions already made
- Ubuntu Server 24.04 LTS is the x86 OS, not Debian: the repo's existing path already targets it. Python is 3.12 there, and code must stay 3.11-compatible for the Pi.
- The service owns tty1 through KMS. Never suggest a desktop, display manager or Xvfb on the show machine.
- The Pi stays supported as `videopi`. The 7040 is `videopc`.
- GBrain: `projects/visualz-pi-installer-pr-8` (installer design), `projects/visualz-recorder-first-x32-test` (Pi recorder dropped 109,406 frames; motivation for this item).

## Open questions
None.

---
## Receiver ack

I will write the first-time OptiPlex 7040 Ubuntu Server guide, document the exact
VZREC filesystem contract, and link it from the Ubuntu Server section of the Pi
guide. Recorder configuration remains a T2 placeholder. I will change the
installer only if investigation confirms a 24.04 amd64 defect, with a regression
test if needed. I will run verification and orch-deslop, commit a return handoff,
and open a draft PR. No open questions.

Amendment acknowledged (lead commit e7b3ff9): install the OS on the 128 GB
Toshiba M.2 2230 NVMe, document BIOS update and 2230 mounting support, and put
VZREC on one partition spanning a separate SATA SSD or HDD. I will replace
the original partition layout without merging or rebasing main.

---
## Return
