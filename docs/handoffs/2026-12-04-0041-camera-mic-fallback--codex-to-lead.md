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
- **In / files owned:** `visualz/capture/__init__.py`, `visualz/camera/service.py` (ownership extended by human and lead in fix round 1), new `tests/capture/test_capture_microphone.py`, own 0041 handoffs. After round 5 the PR leaves `visualz/camera/service.py` and `tests/camera/` unchanged.
- **Out:** audio Analyser, UI, deployment, other work items, dependencies.
- Existing capture tests were not modified.

## Acceptance criteria
- Busy or otherwise failing ALSA input falls back to video-only within one restart and publishes the stderr reason.
- Free input keeps the existing audio command and reports active after media arrives; disabled input remains disabled.
- Video-only capture stays online with no further restarts while the mic is busy.
- The mic is tried again only on a natural capture restart (camera or process failure) or a service restart, never by restarting a working stream (round 5, human decision).
- Subprocess cleanup and stderr operations remain outside the state lock; process poll behavior is unchanged.

## Verify with
```bash
python3.11 -m venv .venv && .venv/bin/pip install -e '.[dev]'
.venv/bin/ruff check . && .venv/bin/pytest --basetemp=.venv/r5-full
```

## Open questions
None.

## Return
- **Outcome:** done.
- **PR:** https://github.com/pepperhorn/visualz/pull/58 (draft).
- **Commits:** fea7b9e (ack), fa816c5 (implementation, tests, return); 87e0f82 (PR URL); ce2e49a (inbox intent protection and independent decoder fallback); b4442f5 cancels retry waits at shutdown; faf8818 limits that cancel to starts waiting on a stalled retry (round 4); fbff5e1 removes the live mic retry (round 5).
- **What changed:** capture detects ALSA errors from the bounded stderr tail, omits ALSA input and audio mapping on fallback, exposes `microphone: {state, reason}`, and tries the mic again only on a natural capture restart.
- **Verification output:**
  ```text
  All checks passed!
  ================= 947 passed, 317 skipped in 237.28s (0:03:57) =================
  ```
  Both round-two full runs passed (first: 947 passed, 317 skipped in 232.15s). All 20 microphone tests passed. Focused microphone and camera lifecycle verification: 35 passed in 26.23s. Skips are the suite's existing optional environment/browser tests.
- **orch-deslop:** reviewed code, tests, return prose, and PR prose. No unnecessary comments or defensive code needed removal. Fix-round verification above passed after the cleanup review; no code cleanup was needed.
- **Decisions made:**
  - Detect errors from the actual capture subprocess instead of opening the microphone a second time or consulting the Analyser. Recognize ALSA error lines and explicit microphone-input open errors; unrelated camera failures retain audio on restart.
  - (Round 5, human decision; replaces the rounds 1–4 idle retry, start intents, retry wait and shutdown cancel hook.) A confirmed mic failure makes the next attempt video-only. Any later restart caused by a camera or process failure, or a service restart, tries the mic again. Nothing restarts a working stream for the mic.
  - Decide ALSA and decoder fallback independently. Preserve VAAPI after confirmed microphone errors; keep software fallback for unrelated capture/decoder failures. Fake-ffmpeg regressions cover both working and failing VAAPI, independent of videopc hardware availability.
  - Report `active` only after receiving media, `unavailable` with the last microphone failure reason during fallback, `starting` during an audio attempt, `offline` when an attempted/active input loses its capture owner, and `disabled` when no microphone is configured. Successful audio capture clears the reason.
- **Fix round 1:** [review r1](https://github.com/pepperhorn/visualz/pull/58#pullrequestreview-6186593250) found an inbox-to-reservation gap and unconditional decoder fallback. Added receipt-to-application start intents without changing inbox ordering. Added a retry-completion event so late starts wait for media instead of failing offline. Microphone-only failure and deliberate retry preserve the decoder selection; actual capture failures retain software fallback.
- **Fix round 1 verification:** Ruff and both full pytest runs passed; orch-deslop completed. No live deployment or hardware check performed.
- **Fix round 2:** [review r2](https://github.com/pepperhorn/visualz/pull/58#pullrequestreview-6186818563) found that retry waits stacked across queued starts before capture close could wake them. Added cancellation at CameraAPI close receipt and one shared retry deadline. Regression tests use a live ordered recording worker and replacement ffmpeg that emits no media; three queued starts must settle and close must finish within two seconds (manual and linked cases). A separate deterministic test verifies waits of 10, 0, and 0 seconds across three starts without shutdown.
- **Fix round 2 verification:** focused microphone and lifecycle tests: 35 passed in 26.23s. Ruff and both full pytest runs passed; orch-deslop completed without code cleanup. No hardware check or deployment performed.
- **Fix round 4 (Claude Opus 5.5, human's choice):** [review r3](https://github.com/pepperhorn/visualz/pull/58#pullrequestreview-6187035820) found that the shutdown cancel flag rejected every start the drain reached, including on healthy capture. A complete take queued before shutdown failed with no file. Capture now tracks an in-flight retry with `_microphone_retrying`, set at retirement and cleared when the first cluster arrives. `start_recording` rejects a start only when that flag is still set after its wait: `Camera start cancelled: stage shutdown` once the cancellation hook has run, otherwise `Camera microphone retry did not restore streaming`. `cancel_recording_starts` still blocks new retries and wakes waiters. Starts on healthy capture don't wait and drain as on main. Shutdown time: a start waits only during a retry, and the cancellation hook ends that wait at once, so close adds nothing beyond main's drain. Rounds 1–3 fixes are unchanged.
- **Fix round 4 tests:**
  - `test_shutdown_drains_queued_take_on_healthy_capture` (6 cases): uses the real Service and CameraAPI with a live worker. The worker is held on its first item until the real cancellation hook has run. Cases cover a linked Start/Stop/EOF and a manual Start/Stop, each with the mic disabled, unavailable, and recovered after a retry. Every take finalizes or stops with a file and video packets. All 6 fail on b4442f5.
  - `test_shutdown_cancels_three_starts_waiting_for_no_media` now also queues each take's Stop (and EOF for linked takes). Close still finishes within 2 s. Each take fails with `take_error` (manual: `reason`) `Camera start cancelled: stage shutdown`, and linked takes keep `stop_received`.
  - The lifecycle oracle's capture double now models both hooks. It counts pending starts, so the oracle checks the count against start items in the inbox. It cancels only starts that hit a stalled retry. Stalls follow the Service rule: they happen only while idle with no accepted start. A separate RNG drives them, so the original op sequences are unchanged. Coverage: 837 stalls and 649 shutdown-cancelled takes. If the double cancels every start (round 3 behaviour), 4 lifecycle tests fail, including the oracle and `test_stage_shutdown_drains_queued_stop_and_eof`.
- **Fix round 4 verification:** `ruff check .` passed; full pytest: 953 passed, 317 skipped in 239.19 s. orch-deslop found nothing to remove. Worktree for this round: /home/t3box/.t3/worktrees/visualz/t3-055614cc-2ada087c2cd025a8 (local branch `orch/0041-fix-r4` tracking `origin/orch/0041-camera-mic-fallback`, because the original worktree still has that branch checked out). No hardware check.
- **Fix round 5 (simplified; Claude Opus 5.5):** [review r4](https://github.com/pepperhorn/visualz/pull/58#pullrequestreview-6197777083) confirmed the round 4 shutdown fix and found two P2s from the live retry: a silent audio-enabled retry could leave video offline indefinitely, and an audio-only cluster could release a waiting start before video arrived. The human chose to remove the live retry.
  - Capture: a loop-local `microphone_failure` replaces the retry timer. After a confirmed ALSA failure the next attempt runs without `-f alsa`. Any other restart tries the mic again. Removed: `MICROPHONE_RETRY_SECONDS`, `MICROPHONE_RETRY_TIMEOUT`, the retry timer, idle retirement, the retry-in-flight flag and event, `recording_start_pending`, `cancel_recording_starts`, and the `start_recording` wait wrapper.
  - `visualz/camera/service.py` is restored to the branch base (9ab8866) because nothing uses the start or cancel hooks now. Its PR diff is empty. `tests/camera/test_take_lifecycle.py` is restored too, because its round 4 changes only modelled those hooks.
  - Review r4 P1: no retry restarts a working stream, so video-only capture can't be taken offline for the mic. P2: no start waits on media any more. Pre-roll and the pending-keyframe path select only video keyframes (track 1), as on main. That path no longer exists, so there is no audio-only cluster test.
  - Tests (18 in `tests/capture/test_capture_microphone.py`):
    - kept: free, disabled, non-audio failure, other open failures, VAAPI independence, and the six healthy-capture shutdown drain cases (mic disabled, unavailable, active; linked Start/Stop/EOF and manual Start/Stop). Each take finalizes with a file. The worker is now held until `close()` has queued shutdown.
    - new: busy mic stays online with one restart and no further attempts; freeing the mic doesn't restart a running stream or a recording; a natural restart picks up a free mic, or returns to video-only once if it is still busy; a service restart picks up a freed mic.
    - removed: the retry, queued-start-during-retry, retry deadline and stalled-retry shutdown tests.
    - VAAPI-failing case: the attempts are hw+mic (mic busy, keep VAAPI) → hw (VAAPI fails, a natural restart) → software+mic (busy) → software. That's four bounded attempts, then it stays stable.
  - Verification: `ruff check .` passed; full pytest: 945 passed, 317 skipped in 239.09 s. orch-deslop found nothing to remove. No hardware check. After merge, one stage restart on videopc picks up the mic once stage audio moves to the X18.
- **Out-of-scope issues found:** none.
- **Follow-ups:** lead must restore the configured camera microphone on videopc and check both hardware states after merge, as specified in the dispatch.
- **For GBrain (lead to promote):** camera audio is optional per capture generation; the audio Analyser remains independent. Retrying audio must preserve recording reservations as well as active recordings.
