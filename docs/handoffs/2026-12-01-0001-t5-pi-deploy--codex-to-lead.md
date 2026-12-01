# Handoff: 0001-t5 — Pi deployment (codex → lead)

- **Date:** 2026-12-01
- **Type:** return
- **Ledger:** 0001 · **Spec:** [0001](../specs/0001-audio-reactive-visuals.md) · **Plan:** [T5](../plans/0001-audio-reactive-visuals.md)
- **Branch:** orch/0001-t5-pi-deploy
- **Worktree:** /home/t3box/.t3/worktrees/visualz/t3-852f64a0-31648436ddb0deec
- **PR:** https://github.com/pepperhorn/visualz/pull/8 (draft)
- **Base commit:** dd40807
- **Port:** service 5211 (no server run in this worktree; reserved task port 5215)
- **Status:** open (ready for review)

## Goal

Provide an apt-only installer, non-root systemd console service and setup guide for
Pi 2/3 on Raspberry Pi OS Lite Bookworm 32-bit, plus Ubuntu Server x86-64.
Hardware qualification and live deployment remain separate gates.

## Context you need

Read the [dispatch and ack](2026-12-01-0001-t5-pi-deploy--lead-to-codex.md),
[T1 contracts](2026-11-14-0001-t1-scaffold--codex-to-lead.md),
[native renderer ADR](../decisions/0002-native-renderer.md) and
[operator guide](../guides/pi-setup.md). No worker or schema changes were needed.
GBrain search for `visualz` returned zero keyword matches; no relevant pages used.

## Scope

- **In:** installer, separated Pi boot edits, service, hardware/setup notes, boot-edit regression test.
- **Out:** T2–T4, mixer control, recording, access to videopi, live deployment and PR monitoring.
- **Files owned:** `deploy/**`, `docs/guides/pi-setup.md`, task dispatch ack and this return file.
- **Do not touch:** shared contracts, ledger, other task files.

## Acceptance criteria

- [x] Installer uses apt runtime dependencies and copies package, web and tools into `/opt/visualz` without pip.
- [x] Service starts at boot with `Restart=always`, user/group `visualz`, and video/render/audio/input supplementary groups on tty1.
- [x] Pi-specific function configures full KMS, 128 MB GPU memory and a 720p HDMI kernel mode. Originals are backed up; edits are repeatable.
- [x] Ubuntu Server 24.04+ amd64 path skips Pi boot changes and uses the same console service.
- [x] Optional named Wi-Fi join uses NetworkManager's interactive password prompt; existing networking stays in place when omitted.
- [x] Guide covers Pi 2 networking, HDMI, audio interfaces/multichannel USB mixer routing, webcams, recovery and hardware checks.
- [ ] AC17 on hardware: boot to HDMI stage with real audio capture after reboot. Not run; T2 is still a stub at this base.
- [ ] Fresh-image apt/install, actual Wi-Fi join, VT/DRM permissions and Ubuntu display operation require target verification.

## Verify with

```bash
shellcheck deploy/*.sh
.venv/bin/ruff check . && .venv/bin/pytest
.venv/bin/pytest deploy/test_configure_pi.py -q
systemd-analyze verify deploy/visualz.service
bash -n deploy/install.sh
bash deploy/install.sh --help
git diff --check
```

## Return

- **Outcome:** off-device implementation done; hardware acceptance outstanding.
- **Commits:** ack `5ad1af4`, implementation `e698270`; this return document follows it.
- **What changed:** `deploy/install.sh`, `deploy/visualz.service`, `deploy/pi-config.txt`, `deploy/configure-pi.py`, `deploy/test_configure_pi.py`, and the guide above.
- **Verification output:**

  ```text
  shellcheck: exit 0
  ruff: All checks passed!
  pytest: 156 passed, 3 skipped in 11.48s
  boot-edit regression: 1 passed in 0.05s
  systemd-analyze verify: exit 0
  bash syntax/help and diff whitespace: exit 0
  ```

  Systemd verification emitted two host-unit warnings about obsolete CPUAccounting
  in xfs_scrub units; none concerned visualz. Display tests skip without GL.
- **Decisions made:** code is root-owned under `/opt/visualz`; state stays in `/var/lib/visualz/data`. Apt packages supply all runtime imports, so the source module runs directly. Service takes tty1 and conflicts with its getty; SSH/tty2 remain maintenance paths. Installer enables the stage but leaves starting/reboot to the operator. Pi full KMS uses a kernel `video=` argument rather than legacy HDMI mode keys. Wi-Fi needs an existing NetworkManager; Ubuntu networkd/netplan is never replaced automatically. No secrets were accessed or printed.
- **Out-of-scope issues found:** T2's Pi smoke gate remains unresolved, including existing undervoltage/no-HDMI conditions. T1 worker stubs cannot establish real capture even if installation succeeds.
- **Follow-ups:** run the documented fresh-image, non-root console, Wi-Fi, reboot, projector and real-audio checks after power/HDMI and T2 are ready. Qualify Ubuntu with a Mesa GPU separately.
- **For GBrain (lead to promote):** successful root smoke testing does not establish non-root service DRM-master/VT access. Qualify the installed service as well.
- **Orch-deslop:** reviewed code and prose, tightened the display-setting matcher and formatted the helper/test. Full verification rerun passed. No unrelated files changed.

## Open questions

None for this implementation. Live deployment needs dev/prod identification and
separate authorization under the shared-env instructions.
