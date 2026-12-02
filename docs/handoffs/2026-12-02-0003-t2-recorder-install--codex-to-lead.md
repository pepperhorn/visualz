# Handoff: 0003-t2 — Recorder installation (Codex → lead)

- **Date:** 2026-12-02
- **Type:** return
- **Ledger:** 0003 · **Spec:** [USB recording](../specs/0003-usb-recording.md) · **Plan:** [USB recording](../plans/0003-usb-recording.md) (T2)
- **Branch:** `orch/0003-t2-recorder-install`
- **Worktree:** `/home/t3box/.t3/worktrees/visualz/t3-8d0b1115-aa93dea105359cbf`
- **PR:** https://github.com/pepperhorn/visualz/pull/16
- **Base commit:** `c042b91`
- **Implementation commit:** `d667674320685c8a493fd984a7f6d2d6206ed2c9`
- **Port:** recorder 5212; no server started
- **Status:** closed

## Goal

Provide reversible shared ALSA capture and a USB-only, non-root recorder install
for the first operator-run hardware test. Off-device implementation is done.

## Context you need

Read the [dispatch brief](2026-12-02-0003-t2-recorder-install--lead-to-codex.md)
and [operator guide](../guides/recording.md). T1 must be integrated into the
checkout before running this installer. Production Pi access was not used.

## Scope

- **In:** `deploy/alsa/**`, `deploy/visualz-recorder.service`,
  `deploy/recorder-install.sh`, `deploy/test_recorder_install.py`,
  `docs/guides/recording.md` and this task's handoffs.
- **Out:** production installation, recorder logic, UI, formatting, data deletion,
  mount configuration changes, existing Visualz unit/installer changes.
- **Files owned:** exactly the paths above; no other files changed.

## Acceptance criteria

- [x] Validate full 32/18-channel profiles at explicit 44100/48000 rates;
  native preflight refuses any negotiated rate/count/format mismatch.
- [x] Refuse missing, read-only, non-USB or changed-UUID destinations before
  installation/startup; preserve existing takes and provide no SD fallback.
- [x] Separate non-root service and full-width `visualz_capture` dsnoop PCM.
- [x] Document simultaneous readers, Visualz switch, small 16-bit take, full
  channel follow-up, XR18 qualification and manual rollback.
- [x] Local shell, ALSA parser and rendered systemd syntax checks pass.
- [ ] Real simultaneous capture (AC3) and Pi throughput tests (AC10): operator
  work, not claimed from off-device testing.

## Verify with

```bash
shellcheck deploy/*.sh
.venv/bin/ruff check .
.venv/bin/pytest -q deploy
.venv/bin/pytest -q
```

Final output after orch-deslop:

```text
ShellCheck: exit 0
All checks passed!
76 passed in 1.52s
222 passed, 51 skipped in 20.21s
```

The deployment suite parses generated ALSA with libasound and verifies both
rendered systemd profiles. Mount/USB and PCM negotiation tests use fakes;
no actual hardware or system paths are changed. Existing application tests
skip optional display/browser/runtime-dependent coverage in this environment.

## Known gotchas / decisions already made

GBrain pages read: “Visualz stage engine merged”, “Visualz Pi installer merged”.
Keep working direct audio recoverable; hardware qualification remains separate.

## Open questions

None for implementation. The lead should review and integrate with T1 before
an operator attempts the documented procedure.

## Return

- **Outcome:** done for off-device scope.
- **What changed:** a first-install-only script negotiates hardware and checks
  the mounted USB volume as `visualz` before installing dedicated files. It
  copies only T1's recorder package into the existing installation, refuses
  overwrites, and leaves service startup/enablement explicit.
- **Decisions made:** both processes use the existing `visualz` UID for private
  dsnoop IPC (0600); a separate UID would need shared IPC permissions. The
  record directory must be the USB mount point itself, avoiding ambiguous
  nested bind mounts and supporting T1's USB-only contract. Runtime preflight
  pins filesystem UUID. BindsTo/After ties service lifetime to its mount unit.
  ReadWritePaths grants USB access while system files and temporary directories
  remain read-only. Nice=-5 prioritizes the recorder; LimitRTPRIO=10 permits a
  future capture-thread policy without making the service root.
- **Systemd verification:** rendering creates a staging-only mount definition
  because systemd-analyze cannot load the running manager's transient units.
  That mount file is never installed; existing mount management is unchanged.
- **Cleanup:** orch-deslop removed a redundant service directive and an
  implementation note from the installer message; verification passed again.
- **Out-of-scope issues found:** no ownership expansion needed.
- **Follow-ups:** integrate T1, review this PR, then run the documented X32
  smoke before XR18/60-minute qualification. A partial install is rolled back
  using the dedicated paths in the guide; it is not automatically overwritten.
- **For GBrain (lead to promote):** shared PCM clients need the same UID and
  host IPC namespace for this private dsnoop configuration. Full-width capture
  stays fixed even when only a few WAV channels are armed.
