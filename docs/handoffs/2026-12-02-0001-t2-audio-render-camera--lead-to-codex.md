# Handoff: 0001-t2 — Audio, render engine and camera (lead → Codex)

- **Date:** 2026-12-02
- **Type:** dispatch
- **Ledger:** 0001 · **Spec:** [0001](../specs/0001-audio-reactive-visuals.md) · **Plan:** [T2](../plans/0001-audio-reactive-visuals.md#t2--audio-render-engine-eight-modes-camera-worker)
- **Branch:** orch/0001-t2-audio-render-camera · **Worktree:** created by T3
- **PR:** pending · **Base commit:** 5f4fe92 · **Port:** 5212
- **Status:** closed (PR #12 merged; physical acceptance tracked in ledger)

## Goal

Complete the T2 audio-reactive stage, modes and USB camera capture per the approved spec and plan.

## Context you need

T1, T3–T6 are merged. Read the [T1 contract](2026-11-14-0001-t1-scaffold--codex-to-lead.md) and [native renderer ADR](../decisions/0002-native-renderer.md). Pi 3 hardware smoke passed on a selected HDMI input: Broadcom VC4 V3D 2.1, GLES 2, NPOT FBO/upscale and no throttling. X32 alone passed actual 32-channel ALSA capture at 44.1 kHz, S32_LE (24 valid bits), with no throttling. Do not assume 48 kHz or try opening multichannel hardware as stereo. OBSBOT UVC previously delivered 640×360 MJPEG; leave it disconnected on the show Pi until peripheral power is resolved. The ribbon camera is not the T2 target. Related GBrain: projects/visualz-overlay-integration-pr-11.

## Scope

- **In:** all T2 work as defined in plan and spec.
- **Out:** mixer control, multitrack recording, changes to the show Pi and live deployment.
- **Files you own:** visualz/audio/**, visualz/render/**, visualz/camera/** and tests/audio/**, tests/render/**, tests/camera/**, plus own handoff files.
- **Do not touch:** shared interfaces or call sites outside ownership. Report concrete gaps to the lead.

## Acceptance criteria

- [ ] Meet plan T2 criteria with automated audio, render, and optional-camera coverage.
- [ ] Preserve neutral idle behavior without peripherals and verify real multichannel ALSA negotiation through representative tests.
- [ ] Record physical performance, camera and mixer tests that still need the Pi. Do not access it.
- [ ] Open a draft PR and commit the handoff with verification.

## Verify with

```bash
.venv/bin/ruff check .
xvfb-run -a .venv/bin/pytest
```

## Open questions

None. Flag shared-contract gaps before expanding scope.

## Receiver ack

I will implement T2 within audio/render/camera and their tests, preserving the T1 runtime and state contracts. Capture and decoding will run off the render thread; absent devices produce neutral audio and idle visuals. Representative multichannel tests will cover the X32 32-channel, 44.1 kHz, S32_LE case. I will verify under Xvfb, run orch-deslop, and return a draft PR with remaining physical acceptance recorded. No Pi access, deployment, merge or watch.

Read GBrain projects/visualz-overlay-integration-pr-11 and the spec, plan, native renderer ADR and T1 contract. No open questions at acknowledgement.
