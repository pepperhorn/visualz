# Handoff: 0041 — Camera microphone fallback (codex → lead)

- **Date:** 2026-12-04
- **Type:** return
- **Ledger:** 0041 (quick; no spec or plan)
- **Branch:** orch/0041-camera-mic-fallback
- **Worktree:** /home/t3box/.t3/worktrees/visualz/t3-0de90598-0646d642754652a9
- **Base commit:** 9ab8866
- **Port:** 5610 (unused)
- **Status:** closed

## Goal
Keep live capture available when the camera microphone cannot open, and recover microphone audio without restarting the service or interrupting a recording.

## Context you need
- [Dispatch and acceptance criteria](2026-12-04-0041-camera-mic-fallback--lead-to-codex.md).
- [0039 context](2026-12-04-0039-tiny-mic-and-preview-drops--lead-to-codex.md): ALSA adaptation, bounded stderr and nonblocking process polling remain in place.
- GBrain read: `projects/visualz-camera-api-0027-t3` (status nesting and capture lifecycle). No GBrain writes.

## Scope
- **In / files owned:** `visualz/capture/__init__.py`, `visualz/camera/service.py` (ownership extended by human and lead in fix round 1), new `tests/capture/test_capture_microphone.py`, own 0041 handoffs.
- **Out:** audio Analyser, UI, deployment, other work items, dependencies.
- Existing capture tests were not modified.

## Acceptance criteria
- Busy or otherwise failing ALSA input falls back to video-only within one restart and publishes the stderr reason.
- Free input keeps the existing audio command and reports active after media arrives; disabled input remains disabled.
- A still-busy retry falls back once and sets another 60-second cooldown.
- Recovery waits for queued/pending starts, recording/finalization and reserved pre-roll setup. A start arriving during retry waits for the new capture owner.
- Subprocess cleanup and stderr operations remain outside the state lock; process poll behavior is unchanged.

## Verify with
```bash
python3.11 -m venv .venv && .venv/bin/pip install -e '.[dev]'
.venv/bin/ruff check . && .venv/bin/pytest --basetemp=.venv/r2-full
```

## Open questions
None.

## Return
- **Outcome:** done.
- **PR:** https://github.com/pepperhorn/visualz/pull/58 (draft).
- **Commits:** fea7b9e (ack), fa816c5 (implementation, tests, return); 87e0f82 (PR URL); ce2e49a (inbox intent protection and independent decoder fallback); this fix-round commit cancels retry waits at shutdown.
- **What changed:** capture detects ALSA errors from the bounded stderr tail, omits ALSA input and audio mapping on fallback, exposes `microphone: {state, reason}`, and retries while idle.
- **Verification output:**
  ```text
  All checks passed!
  ================= 947 passed, 317 skipped in 237.28s (0:03:57) =================
  ```
  Both round-two full runs passed (first: 947 passed, 317 skipped in 232.15s). All 20 microphone tests passed. Focused microphone and camera lifecycle verification: 35 passed in 26.23s. Skips are the suite's existing optional environment/browser tests.
- **orch-deslop:** reviewed code, tests, return prose, and PR prose. No unnecessary comments or defensive code needed removal. Fix-round verification above passed after the cleanup review; no code cleanup was needed.
- **Decisions made:**
  - Detect errors from the actual capture subprocess instead of opening the microphone a second time or consulting the Analyser. Recognize ALSA error lines and explicit microphone-input open errors; unrelated camera failures retain audio on restart.
  - Retry 60 seconds after a microphone failure, or at a natural restart once that cooldown has elapsed. Failed retries return to video-only. An idle retry briefly interrupts preview and rebuilds the pre-roll buffer.
  - Check for no reservation and no unfinished recording under `Service._lock`, and retire the owner in that same critical section. Process termination, joins, and restart happen outside the lock.
  - Queued manual, linked, and resynced-open starts hold a memory-only capture intent from inbox receipt through application, including rejection. Direct capture starts hold the same intent through setup.
  - Starts arriving after retirement wait outside all locks for the new stream (one shared deadline 10 seconds after retry retirement, then report failure if capture has not recovered), and use its pre-roll or pending-keyframe path. CameraAPI shutdown calls a memory-only cancellation hook before joining the ordered worker. It prevents further mic retries and wakes all start waiters; each queued start settles failed with `Camera start cancelled: stage shutdown`. Existing recordings still stop through the ordered shutdown item. Direct capture close uses the same cancellation state.
  - Decide ALSA and decoder fallback independently. Preserve VAAPI after confirmed microphone errors and deliberate mic retries; keep software fallback for unrelated capture/decoder failures. Fake-ffmpeg regressions cover both working and failing VAAPI, independent of videopc hardware availability.
  - Report `active` only after receiving media, `unavailable` with the last microphone failure reason during fallback, `starting` during an audio attempt, `offline` when an attempted/active input loses its capture owner, and `disabled` when no microphone is configured. Successful audio capture clears the reason.
- **Fix round 1:** [review r1](https://github.com/pepperhorn/visualz/pull/58#pullrequestreview-6186593250) found an inbox-to-reservation gap and unconditional decoder fallback. Added receipt-to-application start intents without changing inbox ordering. Added a retry-completion event so late starts wait for media instead of failing offline. Microphone-only failure and deliberate retry preserve the decoder selection; actual capture failures retain software fallback.
- **Fix round 1 verification:** Ruff and both full pytest runs passed; orch-deslop completed. No live deployment or hardware check performed.
- **Fix round 2:** [review r2](https://github.com/pepperhorn/visualz/pull/58#pullrequestreview-6186818563) found that retry waits stacked across queued starts before capture close could wake them. Added cancellation at CameraAPI close receipt and one shared retry deadline. Regression tests use a live ordered recording worker and replacement ffmpeg that emits no media; three queued starts must settle and close must finish within two seconds (manual and linked cases). A separate deterministic test verifies waits of 10, 0, and 0 seconds across three starts without shutdown.
- **Fix round 2 verification:** focused microphone and lifecycle tests: 35 passed in 26.23s. Ruff and both full pytest runs passed; orch-deslop completed without code cleanup. No hardware check or deployment performed.
- **Out-of-scope issues found:** none.
- **Follow-ups:** lead must restore the configured camera microphone on videopc and check both hardware states after merge, as specified in the dispatch.
- **For GBrain (lead to promote):** camera audio is optional per capture generation; the audio Analyser remains independent. Retrying audio must preserve recording reservations as well as active recordings.
