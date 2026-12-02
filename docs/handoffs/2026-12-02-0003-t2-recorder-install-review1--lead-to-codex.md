# Handoff: 0003-t2 — Recorder installer review fixes (lead → Codex)

- **Date:** 2026-12-02
- **Type:** dispatch addendum
- **Ledger:** 0003 · **Plan:** [USB recording](../plans/0003-usb-recording.md)
- **Branch:** `orch/0003-t2-recorder-install`
- **PR:** https://github.com/pepperhorn/visualz/pull/16
- **Reviewed head:** `eaf939157168a0f5dc62f35c74d58516f68b4c27`

## Goal

Fix both [installer findings](https://github.com/pepperhorn/visualz/pull/16#pullrequestreview-6146011840) identified in independent review. Follow the original [T2 dispatch](2026-12-02-0003-t2-recorder-install--lead-to-codex.md). Work only on T2 paths and preserve the old Visualz install and takes.

## Acceptance criteria

1. Validate the volume actually visible at the recording destination. Reject ambiguous/stacked matches or verify the visible mount against an opened descriptor, and fail if the service's mounted UUID or backing USB device changes. Test two mount entries at one path with the hidden USB first and the visible replacement writable.
2. Reject recording paths masked by the existing sandbox, including `/home`, `/root`, `/run/user`, `/tmp` and `/var/tmp`, with path boundaries and regression coverage before install changes. Document a visible dedicated mount under `/mnt` or `/media`.
3. Render the recorder unit with `--expected-uuid <UUID>` on the app invocation as well as preflight. T1 will implement this optional flag and check the expected UUID against the opened USB destination on every take. Preserve all current flags. Test the rendered unit and update the operator guide.
4. Complete the already planned installer integration with T3: copy source `web/recorder/` to `/opt/visualz/web/recorder/` alongside the Python package for a first Pi test. Keep source and destination validation and the overwrite gate, reject partial/incomplete checkouts before mutation, and document rollback of only these dedicated paths. Test off-device without using T3-owned files.

Keep the same PR and rerun ShellCheck, deployment tests, Ruff and application verification. Update the return handoff with the unit/CLI contract and real hardware checks still pending. Do not access videopi or alter the working main installer.
