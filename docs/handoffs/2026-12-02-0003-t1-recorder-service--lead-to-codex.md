# Handoff: 0003-t1 — Multitrack recorder service (lead → Codex)

- **Date:** 2026-12-02
- **Type:** dispatch
- **Ledger:** 0003 · **Spec:** [USB recording](../specs/0003-usb-recording.md) · **Plan:** [USB recording](../plans/0003-usb-recording.md) (T1)
- **Branch:** `orch/0003-t1-recorder-service` · **Worktree:** created by T3
- **PR:** pending
- **Base commit:** `b5c3522` (plus this brief)
- **Port:** 5231 for development
- **Status:** open

## Goal

Build the first-test milestone recorder backend as a separate Visualz process. Simulated multichannel capture tests must prove WAV bytes, alignment and lifecycle. It must also support native full-width USB capture for hardware testing.

## Context you need

The user asked to test now. Videopi has an X32 X-USB reporting 32 slots, 44.1 kHz and S32_LE, and a 32 GB FAT32 USB thumb drive. XR18 is the original 18-slot target; use negotiated capture properties. See `visualz/audio/device.py` for Bookworm-safe negotiation. Do not assume `pyalsaaudio.PCM` opens a fixed-width device with the default stereo parameters. Coordinate through the plan's CLI/device contract. T2 handles reversible shared-capture install, not your production device.

## Scope

- **In:** first-test milestone per spec and plan. Bounded capture and writer buffering, USB-only WAV and take metadata, channel meters/include, selected depth, pause/resume, events/elapsed/dropouts. Test sample integrity and mount loss/no fallback. Build/test locally with a simulated source. Document the API contract in the return handoff.
- **Out:** live deployment or Pi access, drive formatting, installation changes, mixer control, frontend edits, full-feature acceptance beyond that milestone.
- **Files you own:** `visualz/recorder/**`, `tests/recorder/**`, this task's handoffs.
- **Do not touch:** `visualz/audio/**` without a handback, deploy, web, main, or other agent work.

## Acceptance criteria

- [ ] 16- and 24-bit WAV samples and original 1-based filenames for sparse arm selections; unchanged USB samples apart from width conversion.
- [ ] Correct elapsed recorded time and alignment across pause/resume, known dropout gaps and segment boundaries. No SD fallback or recording against an unmounted path, including after removal.
- [ ] Separate recorder process, transport with Record/Pause/Resume/Stop, per-channel level/clip telemetry, and deterministic tests for real and simulated capture interfaces. Use local-time gig-name/start timestamp without overwriting an existing take.

## Verify with

```bash
.venv/bin/ruff check .
PYTHONPATH=/tmp/visualz-t6-playwright xvfb-run -a .venv/bin/python -m pytest
```

## Known gotchas

GBrain read: “Visualz stage engine merged”, “Visualz Pi installer merged”. No additional recorder decision found. The connected thumb drive must not be erased, and libasound may negotiate different widths on different interfaces. For lost USB mount, don't recreate a path that now resolves onto SD.

## Open questions

None for the first hardware test. Return any later acceptance that remains open.

---
## Receiver ack

I will build the separate recorder process in visualz/recorder and deterministic tests in tests/recorder. I will preserve native full-width capture, sparse channel numbering, 16/24-bit samples, pause-aware time, bounded buffering and USB-only writes. No web, deploy or Pi changes. The return will pin the frontend API. No questions.
