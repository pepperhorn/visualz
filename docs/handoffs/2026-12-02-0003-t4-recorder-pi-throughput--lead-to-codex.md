# Handoff: 0003-t4 — Recorder throughput on videopi (lead → Codex)

- **Type:** dispatch · **Date:** 2026-12-02 · **Ledger:** 0003
- **Branch:** `orch/0003-t4-recorder-pi-throughput` · Base: merged `main` including `c041c6f`
- **Worktree:** isolated T3 worktree
- **Spec/plan:** [USB recording](../specs/0003-usb-recording.md), [plan](../plans/0003-usb-recording.md)
- **Status:** open

## Outcome needed

Fix first hardware smoke failure. The operator must be able to record a clean sparse take and stop promptly while Visualz shares the X32. The lead will do the live qualification once the fix has passed independent review. Do not SSH, deploy, format, or run an agent against videopi yourself.

## Measurements

- T1 [#17](https://github.com/pepperhorn/visualz/pull/17) merged as `9a81432`; T2 [#16](https://github.com/pepperhorn/visualz/pull/16) as `5c5091c`; T3 [#18](https://github.com/pepperhorn/visualz/pull/18) as `c041c6f`. Main: 401 tests with real Bookworm binding enabled.
- videopi, existing X32/X-USB, 32 channels at 44.1 kHz S32_LE. Two concurrent four-second `arecord` clients using `visualz_capture` completed without reported overrun. Both services opened 32-channel capture and Visualz reported no audio error. No undervoltage.
- Approximately 8 seconds recorded (pause excluded) with only channels 1 and 3 at 16-bit to existing FAT32 stick. 352,667 frames/channel, 1,221 drops reported, 109,406 frames replaced with silence over 77 checkpointed spans. Stop HTTP timed out after 12 seconds with writer about 50k frames in; it later completed, producing aligned headers. Both files and checkpoint retained. Original direct X32 PCM restored for Visualz, recorder stopped and not enabled.
- Read-only probe on that host: 234 USB identity/free-space checks/second. `TakeWriter.write()` repeats this expensive check twice for each queued PCM buffer. The ALSA nonblocking source can return partial periods, which may amplify check and syscall overhead. The exact split between upstream XRUN and writer queue overflow was not measured. Do not assume the flash drive's sustained byte rate is the sole cause.
- Prior project context: GBrain `projects/visualz-recorder-installer-pr-16`, plus [operator guide](../guides/recording.md).

## Scope and acceptance

Own `visualz/recorder/**`, recorder tests and these handoffs. Leave Visualz audio/renderer, UI, deploy and existing HTTP contract untouched. Reproduce with fragmented PCM and measured-class per-check overhead. Investigate bounded batching in recorder capture/queue/writer, remove genuinely redundant work without weakening pinned FD, mount/UUID, per-write free space or recovery guarantees. Do not suppress or relabel drops as success. Keep full-width ingest, exact selected sample/channel alignment, reserved memory, pause boundaries, stale take IDs, error/shutdown and checkpoint durability. Re-test sustained overload, latency outliers and mount changes. Provide a focused performance regression measuring operation frequency and a deterministic test for the 44.1 kHz fragmented capture pattern and Stop. Separate what is simulated from actual hardware.

## Verify

Run Ruff, the recorder suite with actual Bookworm bindings where available, full Xvfb/Chromium suite, and orch-deslop. Open draft PR against main, link according to T3 instructions, return exact head and tests. No merge, watch or child work. Open question to resolve via evidence: which hot path(s) dominate under the Pi's fragmented reads?

## Receiver ack

I will reproduce fragmented full-width 44.1 kHz capture with measured-class USB check overhead, bound capture batching and writer work, and verify sparse sample alignment, pause/Stop, overload, mount loss and recovery. Scope is recorder code, recorder tests and task handoffs only. No hardware access, deployment, merge, watchers or children. Base is `1cd2fc4`; branch is `orch/0003-t4-recorder-pi-throughput`. GBrain context read: `projects/visualz-recorder-installer-pr-16` (USB UUID pinning and off-device qualification limits). No open scope questions.
