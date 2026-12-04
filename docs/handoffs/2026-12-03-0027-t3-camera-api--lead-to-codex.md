# Handoff: 0027-t3 — Camera API, saved positions, and record-with-take (lead → codex)

- **Date:** 2026-12-03
- **Type:** dispatch
- **Ledger:** 0027 · **Spec:** ../specs/0027-tiny-live-feed.md · **Plan:** ../plans/0027-tiny-live-feed.md (task T3)
- **Branch:** orch/0027-t3-camera-api · **Worktree:** created by T3
- **PR:** <url once opened>
- **Base commit:** main after #49
- **Port (if running a server):** 5473
- **Status:** open

## Goal
Connect the merged capture service (T1: `visualz/capture/`, #43 and #49) and the PTZ library (T2: `visualz/camera/ptz.py`, #42) to the running stage, and expose them over HTTP so the phone UI (T5, later) can drive them. That means:
- PTZ moves and saved positions
- recording start/stop and status
- the "record with audio take" link to the multitrack recorder

When this is done, AC4 and AC5 work end to end through the API, and AC8's preset storage and migration are covered.

## Context you need
- Spec: `docs/specs/0027-tiny-live-feed.md`:
  - Goals G3 (PTZ, positions), G5 (recording controls, take link) and G6 (generic UVC: no PTZ API features for a camera without pan/tilt/zoom).
  - Acceptance criteria AC4, AC5 and AC8.
- Plan: `docs/plans/0027-tiny-live-feed.md` T3.
- T1 return handoff, including the state-transition table: `docs/handoffs/2026-12-03-0027-t1-capture-service--codex-to-lead.md`.
- T2 return handoff: `docs/handoffs/2026-12-03-0027-t2-ptz-control--codex-to-lead.md`.
- Existing patterns to follow:
  - **Routes:** `visualz/server/__init__.py`, around the `app.router.add_*` block near line 596. The stage API uses `runtime.register_command` and `POST /api/stage/command {target,name,args}`, and status goes through `runtime.publish_status`. Prefer adding commands and status there over a parallel REST surface, unless the existing camera or recorder routes already use REST.
  - **Startup:** `visualz/__main__.py` starts the workers and registers their cleanup.
  - **Settings:** `visualz/schema/settings.json` and `defaults.json`, with migrations in `visualz/schema/migrations.py`.
  - **Recorder:** `visualz/recorder/` runs as its own process. Find out how the stage learns about takes (`recorder/api.py`, `service.py`) and use the least invasive hook. If the link truly needs a change on the recorder side, keep it small and explain it in the return handoff.
- **Human decision:** 6 saved positions by default.

## Scope
- **In:**
  - Starting and stopping the capture service and PTZ controller with the stage, with clean shutdown.
  - PTZ commands:
    - absolute pan, tilt and zoom
    - speed moves for hold-to-move, which must stop on release or when the client disconnects or times out
    - recall a position with a glide, using T2's glide
    - available ranges and current values reported in status
  - Saved positions:
    - 6 slots by default, each with a name, pan, tilt and zoom
    - save the current position into a slot, rename it, recall it
    - stored in settings with a schema version and migration, so older data loads with defaults
  - Recording:
    - start and stop
    - status: elapsed time, file size, free space on VZREC, dropped or late frames, and the last error
  - The "record with audio take" setting: when it's on, starting or stopping a multitrack take starts or stops video too. The video file name shares the take id. Pass the multitrack take's start time as `start_at` to the capture service's `start_recording(take_id=..., start_at=...)` (T7 pre-roll, #51). The video then covers the take start, and the take offset is stored in the sidecar. Report the offset in status.
  - Cameras without PTZ, such as the Zoom Q2n HD: PTZ commands are rejected cleanly and status says PTZ is unavailable.
- **Out:**
  - All UI (`web/**`); that's T5.
  - The renderer's live layer (T4).
  - Hardware runs on videopc (T6; the lead does those).
- **Files you own:**
  - `visualz/server/__init__.py`, camera and recording routes or commands only
  - `visualz/__main__.py`, wiring only
  - `visualz/schema/settings.json`, `visualz/schema/defaults.json` and `visualz/schema/migrations.py`, camera presets and the record-with-take setting only
  - `visualz/recorder/api.py` and `visualz/recorder/service.py`, the take hook only
  - `visualz/capture/__init__.py` and `visualz/camera/ptz.py`, only small additive changes the API needs; list each one in the return handoff
  - new test files under `tests/server/`, `tests/schema/`, `tests/recorder/` and `tests/camera/` for this task
  - your own 0027-t3 handoff files
- **Do not touch:**
  - `web/**`, `visualz/render/**`, `visualz/gl/**`, `visualz/dmx/**`, `deploy/**`
  - existing tests, except where an existing assertion has to change because a settings default was added; explain any such change

## Acceptance criteria
- [ ] AC4 (API side): absolute PTZ, hold-to-move with guaranteed stop, saving and recalling positions with a glide, and values clamped to the reported ranges. Tested against fake V4L2.
- [ ] AC5 (revised; see the spec): with the take link on, a multitrack take start or stop drives video recording, file names share the take id, the recorder's actual take start time is passed as `start_at`, and the stored take offset matches it. Tested with fake ffmpeg and a fake or simulated recorder (`visualz/recorder/sim.py` may help).
- [ ] AC8: tests cover preset storage and migration, including old settings without presets loading with 6 default slots.
- [ ] A camera without PTZ gives clean errors and status, with no crash.
- [ ] A missing camera, or a camera unplugged while running, never stops the stage or HTTP server, and status reports it.
- [ ] `ruff check . && pytest` pass.

## Verify with
```bash
.venv/bin/ruff check . && .venv/bin/pytest
```

## Known gotchas / decisions already made
- **Update 2026-12-04:** your first attempt stopped (correctly) at AC5. The human chose a pre-roll buffer, which was built as T7 and merged in #51 (`4ce4e66`). Read the T7 return handoff, `docs/handoffs/2026-12-03-0027-t7-recording-preroll--codex-to-lead.md`, for the `start_at` interface, the sidecar fields and the buffer caps. The recorder side needs the actual take start time, as a monotonic value or one convertible to it, from the recorder process. A small event carrying it is in scope.
- T1's state machine uses one lock, and every transition goes through it (fix round 5, #49). Don't add flags that bypass it; drive the service through its public methods.
- Hold-to-move must not leave the camera moving if the phone drops off. Use a server-side dead-man timeout, for example: stop if no refresh arrives within about 500 ms.
- PTZ writes are limited to 20 Hz in T2. Don't add a second limiter.
- /tmp on the build host has a small quota, so keep scratch files in your worktree.
- GBrain pages: `projects/visualz-https-control-0030` (the server also listens on 443) and `projects/visualz-dmx-engine-safety-pr-37` (deny-by-default command pattern).

## Open questions
None known. If the recorder take hook needs a cross-process protocol change bigger than a small event or callback, stop and write it up as `Blocked:` in the return handoff.

---
## Receiver ack

Resumed 2026-12-04 after merging origin/main: T7 resolves the prior timing blocker. I will implement the full scope, pass the recorder’s monotonic take start into pre-roll, report offset/fallback status, and retain the existing still-only path unless live capture is configured.

I understand T3 owns stage wiring, PTZ commands with a dead-man stop, six persisted positions, recording status and the audio-take link. I will change only the declared files. Blocked: AC5 requires actual audio/video starts within 100 ms, but capture starts pending until a future keyframe; the recorder starts audio independently. I will verify this existing behavior and return the scope question before changing the recording protocol or capture design.

---
## Return (implementer → lead; write as …--codex-to-lead.md)
