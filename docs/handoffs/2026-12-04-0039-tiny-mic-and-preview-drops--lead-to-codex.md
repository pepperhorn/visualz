# Handoff: 0039 — Tiny camera mic fails on real hardware; misleading dropped-frame count (lead → codex)

- **Date:** 2026-12-04
- **Type:** quick
- **Ledger:** 0039 (found in the first T6 hardware check of 0027 on videopc, after #50 merged)
- **Branch:** orch/0039-tiny-mic-and-preview-drops · **Worktree:** created by T3
- **Base commit:** current main
- **Port (if running a server):** 5590
- **Status:** open

## Goal
Fix two problems found on videopc with the real OBSBOT Tiny (`6e30:fef0`), and add one housekeeping line.

1. **Live capture fails when the camera mic is on.**
   - The default `--camera-microphone hw:CARD=Tiny,DEV=0` (`visualz/__main__.py:47`) opens the mic through ALSA `hw:`. ffmpeg's alsa input asks for 2 channels, but the Tiny mic is mono. ffmpeg fails with "cannot set channel count to 2 (Invalid argument)" and exits 251. The capture service then restarts it in a loop: 12 restarts, `capture_error: "Camera capture exited (251)"`.
   - Measured on videopc: `-f alsa -i plughw:CARD=Tiny,DEV=0` and `-f alsa -channels 1 -i hw:CARD=Tiny,DEV=0` both run. Prefer `plughw:`, because it adapts channels and rate for any camera mic. Make it the default.
   - If someone passes an explicit `hw:` device, either convert it to `plughw:` or document clearly that `plughw:` is expected. Your choice; record it under "Decisions made".
   - Also make ffmpeg's stderr reach the logs when capture exits non-zero. Today only the exit code is visible (`capture_error: "Camera capture exited (251)"`), and the cause was found only by re-running ffmpeg by hand. A bounded tail of stderr in the journal, or in `capture_error`, is enough.
2. **`video.dropped_frames` counts unread preview frames as drops.**
   - In `visualz/capture/__init__.py:826`, a decoded 640×360 preview frame counts as dropped whenever the previous one wasn't read.
   - Nothing reads preview frames until the renderer's live layer (0027-t4) exists. So on videopc `dropped_frames` tracked `frames` exactly (1873 vs 1872), although the H.264 recording had no drops: 210 packets in 7 s at 30 fps.
   - T5 will show this to operators. Report it so that it means something:
     - don't count frames while there is no consumer (no read yet, or none for a while), or
     - rename or split it (for example `preview_unread`) and keep `dropped_frames` for real capture drops.
   - Pick the least invasive option and note it in the return handoff.
3. **Housekeeping:** add `.cloudflare/` to `.gitignore` (human-approved). The Cloudflare CLI caches account metadata there, and it was nearly committed once.

## Files you own
- `visualz/capture/__init__.py`
- `visualz/__main__.py`: lines 45–51 only, the `--camera-*` argument defaults and help. 0040 may edit the render loop in the same file at the same time.
- `.gitignore`
- new tests under `tests/capture/`, and existing `tests/capture/*` only where an assertion depends on the changed command line or counter
- your own 0039 handoff files

## Acceptance criteria
- [ ] The default command line opens the camera mic with `plughw:`, or with an equivalent that works for a mono mic. A unit test asserts the generated ffmpeg command.
- [ ] A capture process that exits non-zero leaves a bounded stderr excerpt in the logs or status. Test it with a fake ffmpeg that writes to stderr and exits 251.
- [ ] `dropped_frames` (or its replacement) stays 0 while no consumer reads frames, and still counts real overwrites once a consumer is reading. Tested.
- [ ] `.cloudflare/` is ignored.
- [ ] `ruff check . && pytest` pass.

## Verify with
```bash
python3.11 -m venv .venv && .venv/bin/pip install -e '.[dev]'
.venv/bin/ruff check . && .venv/bin/pytest
```
Keep scratch files in the worktree, not /tmp, because /tmp has a small quota. The lead re-checks on videopc after merge.

## Known context
- videopc capture with the mic disabled works: 1080p30 H.264 at about 20.7 Mbit/s, a 1 s GOP, pre-roll about 6 MB, take offset 557 ms on a manual start. The stage stays at 59 fps.
- The capture lock rules from T1 and T7 still apply: no I/O under `Service._lock`.

---
## Receiver ack

I will default camera audio to ALSA plughw, retain a bounded ffmpeg stderr tail for failed exits, and count preview overwrites only for a recently active reader. I will add the Cloudflare cache ignore, test these behaviors, run verification and orch-deslop, and return a draft PR. Scope and ownership are clear; no open questions. GBrain context read: projects/visualz-camera-api-0027-t3 (capture status and lifecycle context).

---
## Return (implementer → lead; write as …--codex-to-lead.md)
