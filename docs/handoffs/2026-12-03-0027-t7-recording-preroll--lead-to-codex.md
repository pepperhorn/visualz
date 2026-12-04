# Handoff: 0027-t7 — Recording pre-roll and take offset (lead → codex)

- **Date:** 2026-12-03
- **Type:** dispatch
- **Ledger:** 0027 · **Spec:** ../specs/0027-tiny-live-feed.md (AC5, revised) · **Plan:** ../plans/0027-tiny-live-feed.md (task T7)
- **Branch:** orch/0027-t7-recording-preroll · **Worktree:** created by T3
- **PR:** <url once opened>
- **Base commit:** main at the commit that adds this handoff
- **Port (if running a server):** 5477
- **Status:** open

## Goal
A recording no longer waits for the next keyframe:
- When a recording starts, the capture service writes the stream from the most recent video keyframe at or before the requested start time (a pre-roll). The video file always covers the take start.
- The exact offset from the file's first video frame to the requested take start is stored with the file and returned to the caller.

The camera API task (T3) depends on this to link video to multitrack audio takes (spec AC5).

## Context you need
- **Why this task exists:** T3's blocked return handoff, `docs/handoffs/2026-12-03-0027-t3-camera-api--codex-to-lead.md` (on branch `orch/0027-t3-camera-api`, draft PR #50: `git fetch origin orch/0027-t3-camera-api && git show FETCH_HEAD:docs/handoffs/2026-12-03-0027-t3-camera-api--codex-to-lead.md`). Read its evidence: `visualz/capture/__init__.py:498` keeps a recording pending until a keyframe, and `tests/capture/test_capture_container.py:111` uses a 4 s GOP.
- **Revised spec AC5** (human decision, 2026-12-03): the video file covers the take start through a pre-roll. The offset from the first frame to the take start is stored with the file and is accurate to within 100 ms. The accuracy is qualified on videopc in T6, not here.
- **Current design:**
  - T1's return handoff, `docs/handoffs/2026-12-03-0027-t1-capture-service--codex-to-lead.md`: the relay parses Matroska clusters and SimpleBlock keyframe flags, and finalisation requires video packets.
  - Its state-transition table: one lock, `Service._lock`, owns every transition (fix round 5, #49). Keep to that design. Any new state, such as the pre-roll buffer, is updated under the same lock, and nothing slow (disk I/O, process spawn) runs while holding it.

## Scope
- **In:**
  - **A bounded pre-roll buffer in the relay:** the complete clusters from the latest video keyframe cluster onwards, along with the container header needed to start a valid file.
    - Cap it by bytes and by time. Both caps are configurable, with defaults that cover a 5 s GOP at about 10 Mbit/s.
    - When a new keyframe cluster arrives, drop everything before it.
    - If the cap is hit before a new keyframe, keep the existing pending-until-keyframe behaviour as the fallback, and report it in status.
  - **Starting a recording:**
    - `start_recording(take_id=None, start_at=None)`. `start_at` is a `time.monotonic()` value; if omitted, it means now.
    - Write the header and the buffered clusters from the keyframe at or before `start_at`, then continue live.
    - If no keyframe has been buffered yet (cold start), fall back to pending.
  - **Timing:** map cluster and block timestamps to the monotonic clock at the moment they arrive from ffmpeg, and record how this is done.
    - Store with the file: a JSON sidecar `<file>.json` next to the recording, or Matroska tags, your choice. It holds `take_id`, the requested `start_at` (monotonic and wall clock), the monotonic and wall time of the first video frame, `take_offset_ms` (requested start minus first frame, so ≥ 0 with pre-roll), and the clock-mapping method.
    - Return the same values from `start_recording` and in `status()`.
  - **Stopping:** `stop_recording()` behaves as now. Validation still requires video packets, and a pre-rolled take always has them.
  - **Audio track:** pre-roll the camera mic reference track too, aligned with the same clusters.
- **Out:** HTTP or API wiring and the recorder take link (T3); UI; the renderer; hardware runs on videopc (T6).
- **Files you own:** `visualz/capture/**`, new test files under `tests/capture/`, existing `tests/capture/*` files only where the start behaviour changes (explain each one), and your own 0027-t7 handoff files.
- **Do not touch:** everything else.

## Acceptance criteria
- [ ] AC-a: With a long GOP (the existing 4 s real-ffmpeg fixture), starting mid-GOP produces a file whose first video frame is the previous keyframe, with no pending wait. A take stopped 200 ms after start has decodable video.
- [ ] AC-b: `take_offset_ms` equals the requested start minus the first video frame's mapped time, within one frame interval in a deterministic test with a controlled clock and a fake relay. The sidecar or tags hold every listed field.
- [ ] AC-c: The buffer stays within its byte and time caps. Exceeding the cap without a keyframe falls back to pending and reports it in status. A cold start with no keyframe yet also falls back to pending.
- [ ] AC-d: All earlier capture tests still pass, including the race tests from #43 and #49. The lock rules hold: buffer updates happen under `Service._lock`, and no disk I/O happens under it.
- [ ] AC-e: `ruff check . && pytest` pass.

## Verify with
```bash
python3.11 -m venv .venv && .venv/bin/pip install -e '.[dev]'
mkdir -p .venv/task-tmp
TMPDIR="$PWD/.venv/task-tmp" .venv/bin/ruff check . && TMPDIR="$PWD/.venv/task-tmp" .venv/bin/pytest
```

## Known gotchas / decisions already made
- Human decision: pre-roll, not shorter GOPs or best-effort alignment. Ask the camera for faster keyframes only if that's cheap and optional; it isn't required.
- Memory budget: a few MB. 1080p30 H.264 at about 8 Mbit/s is about 5 MB per 5 s GOP.
- /tmp on the build host has a small quota, so keep scratch files in the worktree (`TMPDIR` as shown above).
- GBrain lesson already captured: a paired start-request timestamp is not actual media alignment, because stream copy waits for a GOP.

## Open questions
None. If the clock mapping can't be done reliably from the ffmpeg pipe, for example because ffmpeg buffers enough to make the arrival time meaningless, say so with measurements in the return handoff and propose an alternative. Don't guess.

---
## Receiver ack
I will buffer complete clusters from the latest video keyframe under Service._lock, start takes from that buffer, and persist/return the mapped first-frame time and take offset. Byte/time caps and cold starts retain the pending fallback. Only capture code, permitted capture tests and these task handoffs will change. Timing qualification on videopc remains T6.

---
## Return (implementer → lead; write as …--codex-to-lead.md)
