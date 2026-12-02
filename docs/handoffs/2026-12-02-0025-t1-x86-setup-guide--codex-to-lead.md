# Handoff: 0025-t1 — x86 setup guide (codex → lead)

- **Date:** 2026-12-02
- **Type:** return
- **Ledger:** 0025
- **Spec:** [0025](../specs/0025-x86-show-host.md)
- **Plan:** [0025, T1](../plans/0025-x86-show-host.md)
- **Disk amendment:** [lead amendment at e7b3ff9](https://github.com/pepperhorn/visualz/blob/e7b3ff9/docs/handoffs/2026-12-02-0025-t1-amendment-disks--lead-to-codex.md)
- **Dispatch:** [lead to codex](2026-12-02-0025-t1-x86-setup-guide--lead-to-codex.md)
- **Branch:** orch/0025-t1-x86-setup-guide
- **Worktree:** /home/t3box/.t3/worktrees/visualz/t3-6a46d36f-a3d44910991c32cf
- **PR:** https://github.com/pepperhorn/visualz/pull/33
- **Base commit:** df38501
- **Port:** 5451 (unused)
- **Status:** closed

## Goal
A first-time operator can install Ubuntu Server 24.04 LTS on the OptiPlex 7040,
prepare recordings storage, install Visualz, and run hardware qualification.

## Context you need
The spec and T1 plan above define the work. The new
[x86 setup guide](../guides/x86-setup.md) is the operator entry point. T2 owns
its recorder placeholder and still waits on item 0003. T3 needs physical hardware.

## Scope
- **In:** BIOS, Ubuntu minimal install, OpenSSH, NVMe OS disk and SATA
  SSD/HDD recordings layout,
  VZREC mount contract, universe, existing installer, connectors/GRUB,
  two-camera checks and qualification checklist.
- **Out:** recorder implementation, Python changes, OBS, DMX, deployment and
  hardware qualification results.
- **Files owned:** docs/guides/x86-setup.md; docs/guides/pi-setup.md (Ubuntu
  section/link); deploy/install.sh; deploy/test_install_x86.py only if the
  installer changed; task 0025-t1 acknowledgement and return documents.
- **Files changed:** both guides and both task handoffs. No installer change.

## Acceptance criteria
- [x] Numbered operator steps cover the handoff scope.
- [x] VZREC is ext4, mounted at /srv/visualz-recordings using UUID= and nofail;
  ownership is visualz:visualz and mode 0750 after installation.
- [x] Recorder configuration is a named T2 placeholder.
- [x] No installer defect was confirmed; install.sh and Pi behaviour are unchanged.
- [x] Required Ruff and pytest verification passed.

## Verify with
```bash
.venv/bin/ruff check . && .venv/bin/pytest
git diff --stat main...HEAD
```

## Known gotchas / decisions already made
- GBrain pages used: projects/visualz-recorder-installer-pr-16 and
  projects/visualz-recorder-first-x32-test. USB mount/UUID safety remains required;
  the failed Pi recording is motivation, not x86 qualification evidence.
- The guide links Dell's BIOS manual and Ubuntu's storage reference. The Ubuntu
  installer creates EFI when the SSD is selected as the UEFI boot device.
- The current camera worker captures stills. The guide tests a fresh photo from
  each camera with both attached, rather than promising a continuous preview.

## Open questions
None for T1. Physical-machine results remain T3 work.

## Receiver ack
The lead acknowledges this return through the ledger.

## Return
- **Outcome:** done
- **Commits:** acknowledgement d65aca5; guide and return in the following commit.
- **What changed:** added the x86 guide and a link from the existing Ubuntu section.
- **Verification output:**

  ```text
  All checks passed!
  ====================== 421 passed, 177 skipped in 26.79s =======================
  ```

  This run includes the disk amendment. The post-cleanup run is recorded in the PR
  body. Tests skipped by this environment include display and browser tests;
  no hardware test or Ubuntu target installation was performed.
- **Decisions made:** reused the existing installer without changes because no
  concrete Ubuntu 24.04 amd64 defect was found. Therefore no new installer test
  file was needed. Applied the lead's e7b3ff9 disk amendment without merging
  or rebasing main: whole 128 GB Toshiba M.2 2230 NVMe for EFI/root, with
  BIOS update and 2230 mounting support; a separate SATA SSD (recommended)
  or 7200 rpm HDD gets one whole-disk VZREC ext4 partition. Commands identify
  the SATA drive by model/serial and use its stable by-id path. The original
  40 GB root/shared SSD layout is superseded. No disk commands were executed.
- **Orch-deslop:** reviewed the full diff and prose. Corrected camera wording
  to describe still capture and removed redundant wording. For the disk amendment,
  tightened the drive-selection prose and checked 11 shell blocks with bash -n.
  Local guide links resolve. No code cleanup was
  needed. Re-ran the required verification block before push.
- **Out-of-scope issues found:** none requiring T1 changes.
- **Follow-ups:** T2 fills recorder configuration after 0003 merges. T3 runs
  the hardware checks and commits docs/guides/x86-qualification.md.
- **For GBrain (lead to promote):** no new hardware finding; this PR supplies
  the operator guide only.

## Review round 1 fixes

Review 6160733666 at f030c62 requested three fixes. All are addressed:

- Disk preparation now uses one subshell with `set -euo pipefail` and an error
  message. It repeats disk identity, SATA transport and serial checks, rejects
  mounted targets, and requires serial confirmation before partitioning. After
  the kernel reread, it checks GPT, a single partition, its parent disk and a
  size spanning the disk before mkfs. UUID output follows successful format,
  ext4 type and VZREC label checks. The other disk blocks chain commands with
  `&&` and tell the operator to stop on error.
- Smoke instructions skip the linked Pi guide's second `cd visualz` and run
  `tools/smoke.py` explicitly from the checkout root.
- NVMe instructions use Reformat only when partitions exist. For blank drives,
  they skip the disabled action and choose Use As Boot Device; EFI/root checks
  remain in place.

Verification: Ruff passed; pytest reported 421 passed, 177 skipped in 25.02s.
All 12 Bash blocks pass syntax checks. An ephemeral test extracted the actual
formatting block from the guide and ran it with mocked disk commands: one
successful case and 15 failure cases passed. Failures covered both parted
commands, partprobe, udevadm, wrong serial, non-GPT, extra partition, wrong
parent, undersized partition, mounted disk, mkfs, filesystem type and label.
It also rejected lsblk and blkid commands that printed expected output but
returned a nonzero exit status.
Pre-format failures never called mkfs; every failure withheld the UUID.
No real disk commands or hardware tests ran. No installer code changed.

Orch-deslop: reviewed the branch diff, review fixes, return text and PR prose.
Kept the disk checks that address the reproduced failure, removed an awkward
line break, and re-ran the required verification before pushing. Post-cleanup
results are recorded in the PR reply.

## Review round 2 fix

Review 6160822402 at cec3352 confirmed the round-one fixes and found one
remaining instruction error: Reformat has no GPT selector. The guide now tells
operators with existing partitions to confirm Reformat in its Reformat/Cancel
dialog. It explains that GPT is automatic on the UEFI-booted amd64 system,
keeps the blank-drive branch, and checks for the ESP at /boot/efi and the
Add GPT Partition action before creating root.

Checked against the Subiquity 24.04.4
[Reformat dialog](https://github.com/canonical/subiquity/blob/24.04.4/subiquity/ui/views/filesystem/delete.py)
and [filesystem model](https://github.com/canonical/subiquity/blob/24.04.4/subiquity/models/filesystem.py).
Only the guide and this return changed; no shell commands or installer code
changed. No hardware test ran.

Orch-deslop: reviewed the complete branch diff and this fix, removed the
invented selector instruction, and checked the return and PR reply prose.
The required Ruff/pytest block passed and was rerun after cleanup; its output
is recorded in the PR reply.
