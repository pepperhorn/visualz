# Handoff: 0003-t1 — Recorder service review fixes (lead → Codex)

- **Date:** 2026-12-02
- **Type:** dispatch addendum
- **Ledger:** 0003 · **Spec:** [USB recording](../specs/0003-usb-recording.md) · **Plan:** [USB recording](../plans/0003-usb-recording.md) (T1)
- **Branch:** `orch/0003-t1-recorder-service`
- **PR:** https://github.com/pepperhorn/visualz/pull/17
- **Reviewed head:** `b802219b566c27002b49c05b7bc75876eb735757`
- **Status:** open

## Goal and context

Address all six [round 1 findings](https://github.com/pepperhorn/visualz/pull/17#pullrequestreview-6146004178) before the recorder is used on videopi. The [original dispatch](2026-12-02-0003-t1-recorder-service--lead-to-codex.md) and first-test milestone still apply. T2 installer and T3 frontend work proceed on their own files. Preserve the existing HTTP, WS and CLI contract unless a conflict needs a lead decision.

## Scope and acceptance

1. Bind the USB check to the opened directory descriptor's kernel mount ID and device, not the deepest path match. Validate that ID's backing device against mount info and verify the original path still opens the same mount/directory. Keep all take writes on relative pinned FDs. Reproduce the stacked local-over-USB false positive and confirm it cannot create any file.
2. Make take publication and the capture-failure transition consistent. If capture dies while the writer is opening a take, Record must fail and finalize or abandon the opened take. The state must never settle as recording with a dead capture thread. Test with the review's deterministic barrier.
3. Close tracked WS clients during aiohttp shutdown, before waiting for handlers. With a connected client and active take, graceful shutdown must finish below the service stop timeout and publish a playable checkpoint.
4. Separate mount identity from reserve enforcement. Stop audio writes at the reserve, and use the reserve to checkpoint only fully written common frames. If the USB mount is gone, preserve the prior checkpoint. Test low space during and between completed blocks.
5. Write and sync metadata to a sibling temporary file through the pinned take descriptor, then replace it atomically. Retain and document a common durable frame boundary for recovery if a checkpoint is interrupted between individual WAV header updates. Test interruption and ENOSPC inside a checkpoint, not only after it.
6. Bound the logical timeline backlog as well as memory. Preserve alignment and exact silence for transient losses. When disk throughput is persistently too slow, stop at a recoverable boundary with a clear error rather than waiting indefinitely on Stop. Test a continuously slow writer.

**Files owned:** `visualz/recorder/**`, `tests/recorder/**`, and your return handoff. No live Pi, deploy, UI, or edits to the existing audio package. Use the same PR. Report any restore/recovery procedure for the operator guide.

## Verify with

```bash
.venv/bin/ruff check .
PYTHONPATH=/tmp/visualz-t6-playwright xvfb-run -a .venv/bin/python -m pytest
```

Rerun your actual Bookworm binding tests as well. Include the exact new head and full verification in the updated return handoff. Hardware mount loss and audio throughput still need separate testing.
