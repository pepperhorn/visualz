# Handoff: 0001-t5 — Pi deployment (codex → lead)

- **Date:** 2026-12-01
- **Type:** return
- **Ledger:** 0001 · **Spec:** [0001](../specs/0001-audio-reactive-visuals.md) · **Plan:** [T5](../plans/0001-audio-reactive-visuals.md)
- **Branch:** orch/0001-t5-pi-deploy
- **Worktree:** /home/t3box/.t3/worktrees/visualz/t3-852f64a0-31648436ddb0deec
- **PR:** https://github.com/pepperhorn/visualz/pull/8 (draft)
- **Base commit:** dd40807
- **Port:** service 5211 (no server run in this worktree; reserved task port 5215)
- **Status:** closed (PR #8 merged; hardware acceptance tracked in ledger)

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
.venv/bin/pytest deploy -q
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

## Review round 1 fixes

Review: https://github.com/pepperhorn/visualz/pull/8#pullrequestreview-6126994375
at `133752b5d62572f4da83d1b0527c30f61aa78e91`. All five findings addressed:

1. Boot writes: backups, include and both boot replacements are staged beside
   their destinations and flushed/fsynced before any rename. Same-filesystem
   atomic replacement activates them, then directory metadata is fsynced.
   Failed staging removes temporary files and leaves active boot files unchanged.
   Regression tests inject full-disk failures at every staging flush and reproduce
   the reviewer's 40-byte RLIMIT_FSIZE failure without modifying live boot files.
2. Firmware memory: `gpu_mem=128` now lives directly in the main `config.txt`
   managed `[all]` block. Only KMS directives remain in the include. The repeat-run
   test checks placement and retained original backups.
3. Install destinations: `install-paths.sh` refuses symlinked roots, ancestors or
   managed directories, other file types, and aliased/nested source checkouts.
   Preflight runs before packages/boot changes and again before stopping the
   service or copying code. Scratch-tree regressions keep unrelated sentinel
   content intact for symlinks, dangling links and unexpected files.
4. Kernel arguments: only HDMI-A-1 tokens before `--` are edited. Quoted values,
   whitespace, other connectors and init arguments retain their original text.
   An absent mode is inserted before the kernel/init boundary.
5. Saved resolution: the unit no longer supplies `--size`; app settings and
   profile defaults control stage resolution. Pi physical HDMI stays at 720p.

Added owned files: `deploy/install-paths.sh`, `deploy/test_install_paths.py`.
The operator guide records destination requirements and saved-resolution behavior.

Post-deslop verification: ShellCheck and ruff clean; full pytest 156 passed,
3 display-dependent skips; deployment pytest 28 passed; systemd unit verification,
Bash syntax/help and whitespace checks pass. The same unrelated host xfs_scrub
warnings remain. Orch-deslop simplified the path checks and kept the failure
cleanup in the staging helper; verification was rerun after cleanup. No target
installation, hardware checks, videopi access, merge or PR monitoring occurred.

## Review round 2 fixes

Review: https://github.com/pepperhorn/visualz/pull/8#pullrequestreview-6127070326
at `9f6671063b6a21d4900039b49e406fee0481ad32`. Both findings addressed:

1. The boot edit now retires RAM-specific `gpu_mem_256`, `gpu_mem_512` and
   `gpu_mem_1024` directives along with generic `gpu_mem`. The main managed
   `[all]` block supplies `gpu_mem=128`. The regression fixture has both generic
   and 1024 MB keys, including a conditional override, checks the sole active
   value, and confirms unchanged original backups across repeat runs.
2. Boot preflight rejects non-default `cmdline=` filenames, nonempty `os_prefix`
   and custom includes, even under conditional sections. Only explicit default
   `cmdline.txt` and the owned include are supported. This deliberately avoids
   guessing firmware filter/include selection. Errors identify the unsupported
   directive and instruct the operator to review/consolidate the configuration.
   The installer runs read-only `--check` before apt or target modifications;
   configure rechecks before staging. CLI errors have no traceback.

New regressions cover the exact custom command-line reproduction, filtered and
multiple command-line selectors, custom includes, os_prefix, explicit defaults,
read-only validation and rejection with all files unchanged. All round 1 staging,
file-limit, symlink, kernel-argument and saved-resolution tests remain passing.

Orch-deslop: removed repeated key normalization, grouped test imports, and reviewed
code, guide and handoff prose. Full verification rerun: ShellCheck and ruff clean;
pytest 156 passed with 3 display-dependent skips; deployment suite 37 passed;
systemd unit verification, Bash syntax/help and whitespace checks pass. Systemd
still emits the same unrelated host xfs_scrub CPUAccounting warnings. Hardware
acceptance remains outstanding; no videopi access, deployment, merge or monitoring.

## Review round 3 fix

Review: https://github.com/pepperhorn/visualz/pull/8#pullrequestreview-6127131743
at `72bb284e3e2d23ece0800b2d22cfff4dc02ef633`.

Boot preflight now rejects `upstream_kernel` unless explicitly disabled with `0`,
including directives under filters and enabled entries followed by a disabled
entry. This prevents implicit selection of `upstream/cmdline.txt`. The existing
read-only installer check runs before apt or any target modification; the edit
path repeats the same validation before staging files.

Regression coverage exercises both CLI validation and editing against fixtures
with root and upstream command-line files plus kernel/DTB filenames. Enabled,
filtered, whitespace/comment and hexadecimal cases fail clearly with all fixture
files unchanged. Explicit zero and commented-out enablement still permit the
standard boot edit. All earlier regression tests remain passing.

Orch-deslop removed an unnecessary mixed-type conversion from the new fixture and
reviewed the five-line guard and guide prose. Verification rerun: ShellCheck and
ruff clean, full pytest 156 passed and 3 display-dependent skips, deployment suite
46 passed; systemd verification, Bash syntax/help and whitespace checks pass.
Only the existing unrelated host xfs_scrub CPUAccounting warnings remain. No
videopi access, deployment, merge or monitoring. Hardware acceptance stays open.
