# Handoff: 0027-t3 — Camera API timing blocker (codex → lead)

- **Date:** 2026-12-03
- **Type:** return
- **Ledger:** 0027 · **Spec:** [0027](../specs/0027-tiny-live-feed.md) · **Plan:** [T3](../plans/0027-tiny-live-feed.md)
- **Branch:** orch/0027-t3-camera-api
- **Worktree:** /home/t3box/.t3/worktrees/visualz/t3-18ba8cf4-2c84998f457b6667
- **PR:** https://github.com/pepperhorn/visualz/pull/50 (draft)
- **Base commit:** ad8d11bafa2b4a03b3d062afd3a001612b227368
- **Port:** 5473 (unused)
- **Status:** blocked

## Goal
Wire capture and PTZ into the stage, expose camera commands/status, persist six positions and link video to multitrack takes. The [dispatch](2026-12-03-0027-t3-camera-api--lead-to-codex.md) defines the complete scope and acceptance criteria.

## Context you need
Read the [capture return](2026-12-03-0027-t1-capture-service--codex-to-lead.md), especially its keyframe warning and shared-lock state table, and the [PTZ return](2026-12-03-0027-t2-ptz-control--codex-to-lead.md). The [native renderer ADR](../decisions/0002-native-renderer.md) governs dependencies.

GBrain pages consulted: `projects/visualz-https-control-0030` (HTTPS and HTTP coexist), `projects/visualz-dmx-engine-safety-pr-37` (deny-by-default controls), and search results for `visualz`. Repository docs govern this task.

## Scope
- **In / files owned:** camera commands in `visualz/server/__init__.py`; wiring in `visualz/__main__.py`; camera settings in `visualz/schema/{settings.json,defaults.json,migrations.py}`; take hooks in `visualz/recorder/{api.py,service.py}`; small additive API changes in `visualz/capture/__init__.py` and `visualz/camera/ptz.py`; new task tests under `tests/{server,schema,recorder,camera}/`; own handoffs.
- **Out:** UI, renderer, GL, DMX, deployment and hardware qualification. No edits outside ownership.
- **Changed:** only the dispatch acknowledgement and this return handoff. No application code changed.

## Acceptance criteria
- [ ] AC4: absolute PTZ, hold dead-man stop, clamping and saved-position glides.
- [ ] AC5: linked take start/stop, shared identifiers and actual starts within 100 ms.
- [ ] AC8: six default positions, storage and migration tests.
- [ ] Non-PTZ/missing/unplugged cameras leave stage and HTTP running.
- [ ] Implementation verification (no implementation attempted; baseline verification below).

## Open questions
Blocked: AC5 cannot be guaranteed by the current capture interface and a simple recorder event hook. Which scope should the lead approve to synchronize actual media starts?

Evidence:
- `visualz/capture/__init__.py:498`: a newly published recording discards clusters until a video keyframe arrives. `start_recording()` returns with `pending=True`; it does not wait for actual media start or expose its timestamp.
- `tests/capture/test_capture_container.py:111`: the existing real-ffmpeg long-GOP regression starts mid-GOP and asserts the recording remains pending after 200 ms. The fixture uses a four-second GOP. A short take ending before that keyframe has zero video packets and fails validation (`:140`).
- `visualz/recorder/service.py:103`: audio starts after its writer allocates the take and returns the name/UUID. `submit()` accepts samples immediately once state is `recording` (`:159`). There is no cross-process prepare/commit or shared media-start signal.
- Calling both APIs within 100 ms would only align requests. It would not satisfy the stated actual-start requirement. Polling the recorder cannot repair missing video before the next keyframe.

Recommendation: plan a coordinated arm/start protocol with observable media timing, and qualify its latency before resuming T3. Delaying audio until a video-ready event also needs a common timing definition and measurement; an event alone does not account for buffered camera timestamps or muxer latency. Alternatively the human may explicitly defer the 100 ms requirement to a separate task, allowing T3 to deliver best-effort linked requests with the limitation stated. This handback makes neither decision.

The dispatch permits only small additive capture API changes and a small recorder hook, and explicitly instructs stopping when the protocol needs a larger change. AGENTS.md §7 requires escalation when the plan or scope needs to change.

## Verify with
```bash
python3.11 -m venv .venv && .venv/bin/pip install -e '.[dev]'
mkdir -p .venv/task-tmp
TMPDIR="$PWD/.venv/task-tmp" .venv/bin/pytest -q 'tests/capture/test_capture_container.py::test_mid_gop_recording_contains_decoded_video[h264-False]'
TMPDIR="$PWD/.venv/task-tmp" .venv/bin/ruff check . && TMPDIR="$PWD/.venv/task-tmp" .venv/bin/pytest
git diff --stat main...HEAD
```
Scratch and pytest temporary data stay under the ignored worktree venv. No secrets or hardware needed.

## Receiver ack
Lead acknowledges through the ledger; implementer does not edit it.

## Return
- **Outcome:** blocked
- **Commits:** acknowledgement d0b489e; return handoff committed separately.
- **What changed:** recorded the AC5 blocker and concrete source/test evidence.
- **Verification output:**
  ```text
  Targeted real-ffmpeg mid-GOP regression: 1 passed in 5.91s
  All checks passed!
  ================= 805 passed, 270 skipped in 138.24s (0:02:18) =================
  ```
  Full baseline verification ran after orch-deslop review. The targeted test confirms video remains pending after 200 ms; baseline success does not qualify AC5.
- **Decisions made:** no timing-contract changes or cross-process protocol invented. No application code attempted after discovering the blocker.
- **orch-deslop:** reviewed the two owned documents and planned PR body for redundant prose; no code cleanup needed. Baseline verification follows the prose review.
- **Out-of-scope issues found:** capture keyframe gating prevents an API-only guarantee of 100 ms actual media alignment.
- **Follow-ups:** lead resolves timing scope, updates task brief, and redispatches T3. PTZ/preset work remains unimplemented.
- **For GBrain (lead to promote):** do not equate paired start request timestamps with actual audio/video media alignment; stream-copy recording can wait for a later GOP.
