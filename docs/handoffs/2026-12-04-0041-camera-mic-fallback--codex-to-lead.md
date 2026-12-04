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
- **In / files owned:** `visualz/capture/__init__.py`, new `tests/capture/test_capture_microphone.py`, own 0041 handoffs.
- **Out:** audio Analyser, API/UI, deployment, other work items, dependencies.
- Existing capture tests were not modified.

## Acceptance criteria
- Busy or otherwise failing ALSA input falls back to video-only within one restart and publishes the stderr reason.
- Free input keeps the existing audio command and reports active after media arrives; disabled input remains disabled.
- A still-busy retry falls back once and sets another 60-second cooldown.
- Recovery waits for recording/finalization and reserved pre-roll setup. An incoming Start cannot reserve a retired generation.
- Subprocess cleanup and stderr operations remain outside the state lock; process poll behavior is unchanged.

## Verify with
```bash
python3.11 -m venv .venv && .venv/bin/pip install -e '.[dev]'
.venv/bin/ruff check . && .venv/bin/pytest --basetemp=.venv/test-tmp
```

## Open questions
None.

## Return
- **Outcome:** done.
- **PR:** https://github.com/pepperhorn/visualz/pull/58 (draft).
- **Commits:** fea7b9e (ack), fa816c5 (implementation, tests, return); this commit records the PR URL.
- **What changed:** capture detects ALSA errors from the bounded stderr tail, omits ALSA input and audio mapping on fallback, exposes `microphone: {state, reason}`, and retries while idle.
- **Verification output:**
  ```text
  All checks passed!
  ================= 937 passed, 317 skipped in 232.79s (0:03:52) =================
  ```
  Both full runs passed (first: 937 passed, 317 skipped in 237.09s). All 10 new microphone tests passed. Skips are the suite's existing optional environment/browser tests.
- **orch-deslop:** reviewed code, tests, return prose, and PR prose. No unnecessary comments or defensive code needed removal. Final verification above includes the microphone status lifecycle correction.
- **Decisions made:**
  - Detect errors from the actual capture subprocess instead of opening the microphone a second time or consulting the Analyser. Recognize ALSA error lines and explicit microphone-input open errors; unrelated camera failures retain audio on restart.
  - Retry 60 seconds after a microphone failure, or at a natural restart once that cooldown has elapsed. Failed retries return to video-only. An idle retry briefly interrupts preview and rebuilds the pre-roll buffer.
  - Check for no reservation and no unfinished recording under `Service._lock`, and retire the owner in that same critical section. Process termination, joins, and restart happen outside the lock. Starts arriving after retirement fail as offline and cannot attach to the discarded pre-roll.
  - Report `active` only after receiving media, `unavailable` with the last microphone failure reason during fallback, `starting` during an audio attempt, `offline` when an attempted/active input loses its capture owner, and `disabled` when no microphone is configured. Successful audio capture clears the reason.
- **Out-of-scope issues found:** none.
- **Follow-ups:** lead must restore the configured camera microphone on videopc and check both hardware states after merge, as specified in the dispatch.
- **For GBrain (lead to promote):** camera audio is optional per capture generation; the audio Analyser remains independent. Retrying audio must preserve recording reservations as well as active recordings.
