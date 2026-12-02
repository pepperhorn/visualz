# Handoff: 0003-t2 — Recorder installation (Codex → lead)

- **Date:** 2026-12-02
- **Type:** return
- **Ledger:** 0003 · **Spec:** [USB recording](../specs/0003-usb-recording.md) · **Plan:** [USB recording](../plans/0003-usb-recording.md) (T2)
- **Branch:** `orch/0003-t2-recorder-install`
- **Worktree:** `/home/t3box/.t3/worktrees/visualz/t3-8d0b1115-aa93dea105359cbf`
- **PR:** https://github.com/pepperhorn/visualz/pull/16
- **Base commit:** `c042b91`
- **Initial implementation:** `d667674320685c8a493fd984a7f6d2d6206ed2c9`
- **Review fix implementation:** `7b83d4ea297a395587d6855f35484c5adf5cff05`
- **Port:** recorder 5212; no server started
- **Status:** closed

## Goal

Provide reversible shared ALSA capture and a USB-only, non-root recorder install
for the first operator-run hardware test. Off-device implementation is done.

## Context you need

Read the [dispatch brief](2026-12-02-0003-t2-recorder-install--lead-to-codex.md)
and [operator guide](../guides/recording.md). T1 (including optional `--expected-uuid`) and T3's built `web/recorder` must
be integrated into the checkout before running this installer. Production Pi access was not used.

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
shellcheck deploy/*.sh deploy/alsa/*.sh
.venv/bin/ruff check .
.venv/bin/pytest -q deploy
.venv/bin/pytest -q
```

Final output after orch-deslop:

```text
ShellCheck: exit 0
All checks passed!
117 passed in 2.88s
222 passed, 51 skipped in 21.18s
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
  copies T1's recorder package and T3's built page into their dedicated
  destinations, refuses overwrites, and leaves service startup/enablement explicit.
- **Decisions made:** both processes use the existing `visualz` UID for private
  dsnoop IPC (0600); a separate UID would need shared IPC permissions. The
  record directory must be the USB mount point itself, avoiding ambiguous
  nested bind mounts and supporting T1's USB-only contract. Runtime preflight
  pins filesystem UUID and block major/minor identity. It rejects multiple exact
  mount matches and compares the opened directory device with findmnt and the
  source block node; a changed visible volume fails closed. BindsTo/After ties service lifetime to its mount unit.
  ReadWritePaths grants USB access while system files and temporary directories
  remain read-only. Nice=-5 prioritizes the recorder; LimitRTPRIO=10 permits a
  future capture-thread policy without making the service root.
- **Systemd verification:** rendering creates a staging-only mount definition
  because systemd-analyze cannot load the running manager's transient units.
  That mount file is never installed; existing mount management is unchanged.
- **Cleanup:** orch-deslop removed a redundant service directive and an
  implementation note initially; review cleanup removed a duplicate import and
  corrected rollback prose. Verification passed again.
- **Out-of-scope issues found:** no ownership expansion needed.
- **Follow-ups:** integrate T1, review this PR, then run the documented X32
  smoke before XR18/60-minute qualification. A partial install is rolled back
  using the dedicated paths in the guide; it is not automatically overwritten.
- **For GBrain (lead to promote):** shared PCM clients need the same UID and
  host IPC namespace for this private dsnoop configuration. Full-width capture
  stays fixed even when only a few WAV channels are armed.

## Review round 1

Criteria read from commit `32b888c36629491f8632f99aefb84b09ebbad31b`,
`docs/handoffs/2026-12-02-0003-t2-recorder-install-review1--lead-to-codex.md`.

- **P1:** select all exact mount-point matches in list form and refuse anything
  except one row. Verify the opened destination's device number against that
  row and the block node. Startup pins UUID and major/minor; the app receives
  `--expected-uuid <UUID>` so T1 can enforce the selected identity on every take.
  Existing host/port/device/channels/rate/record-dir flags remain unchanged.
- **P2:** reject paths at or below `/home`, `/root`, `/run/user`, `/tmp`, and
  `/var/tmp` before changes. Prefix lookalikes remain valid. The guide recommends
  a visible dedicated mount under `/mnt` or `/media`.
- **Packaging:** validate the T1 module set and built T3 HTML/CSS/JS before any
  copy. Reject symlinks, special files, overlapping source/destination paths,
  and existing recorder destinations. Copy both dedicated trees. Off-device
  fixtures exercise the actual path gate and copy function; sibling files were
  only inspected via git, never edited or copied into this worktree.
- **Guide:** stop recorder before restoring the direct device with Visualz's UI
  still running, then stop Visualz and remove the dedicated config. Both recorder
  directories can be moved aside as backups before reinstall. Documented that
  the base installer syncs/deletes both whole trees, which can prepopulate the
  overwrite gates or remove recorder code when run from an older checkout.
- **Remaining:** no hardware sharing, negotiation, throughput or deployment was
  performed. Lead must integrate the coordinated T1 UUID flag and T3 assets,
  obtain fresh review, and arrange the operator-run X32/XR18 qualification.

## Review round 2 fix

The required source paths must now be nonempty readable regular files. Before modifying the installation, the script runs the checked-out recorder's CLI help as the existing service user, with bytecode writes disabled, and requires the advertised UUID flag. Off-device tests reject a directory masquerading as any required file and an older backend without the flag, before either recorder tree is copied.

## Review round 3 fix

Preflight now requires the recorder recovery module as a nonempty readable regular file. The packaging test rejects a missing module or directory placeholder before writing either installed tree.
