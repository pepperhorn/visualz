# Handoff: 0038 — Camera r6 follow-ups (codex → lead)

- **Date:** 2026-12-04
- **Type:** return
- **Ledger:** 0038 (quick)
- **PR:** https://github.com/pepperhorn/visualz/pull/55 (draft)
- **Initial implementation:** 2817125 (acknowledgement b126607)
- **Branch:** orch/0038-camera-r6-followups
- **Worktree:** /home/t3box/.t3/worktrees/visualz/t3-c7568629-c9617013d010f2ee
- **Base:** f416abe (includes #50, f6e69e0)
- **Port:** 5780 (unused)
- **Status:** ready for independent review

## Goal and context
Fix both [#50 r6 findings](https://github.com/pepperhorn/visualz/pull/50#pullrequestreview-6183411642): disconnected holds reaching PTZ dispatch, and uncapped overflow bookkeeping replaying completed takes. [Dispatch](2026-12-04-0038-camera-r6-followups--lead-to-codex.md), [prior design and r5 fixes](2026-12-03-0027-t3-camera-api--codex-to-lead.md), [spec](../specs/0027-tiny-live-feed.md), [plan](../plans/0027-tiny-live-feed.md).

## Scope and files owned
Changed `visualz/camera/service.py`, the lead-approved additive hold guard in `visualz/camera/ptz.py`, `tests/camera/test_camera_api.py`, `tests/camera/test_take_lifecycle.py`, and own 0038 handoffs. No server edits were needed. Hardware qualification, UI, capture/recorder code, settings and ledger are outside this task.

## Changes and decisions made
- Each connection has a `HoldCancellation` Event with a short claim condition. Disconnect sets the flag under that condition. Dispatch evaluates cancellation and deadline and commits the write under the same condition; the ioctl follows after releasing it. A write committed before cancellation acquired the condition is allowed and is followed by the dead-man stop. The condition is separate from existing controller I/O serialization, so slow device I/O cannot block disconnect. The existing 20 Hz limiter remains the only limiter. The lead approved this additive `ptz.py` change and the separate claim condition.
- A trailing overflow summary stores the lost-event count and the latest open take, including idle snapshots clearing it. Receipt mutates it only under the inbox lock. Retained events or other ordered inputs end that interval; they are never reordered across its summary. The worker removes the summary under the lock, then interrupts for the gap and reconciles its final open state outside the lock. Window losses within that interval join the same count. EOF remains after the summary.
- The seeded 3,000-sequence receipt oracle and lifecycle model now understand overflow summaries. Manual Stop remains manual-only.

## Acceptance and regression evidence
- Both new WebSocket cases use real aiohttp sockets, fake V4L2 and the normal autostart PTZ worker. Submission is gated after service validation. One variant closes before submission; the other closes with the speed already pending inside PTZ. Dispatch runs before the motion lock is released to the dead-man, so an eventual stop cannot hide a stale nonzero write.
- Both flood cases fill the default 4,096-event cap, then deliver 10,000 completed takes as recording/idle snapshots with the normal 64-event window, followed by EOF. The inbox grows by only a summary and EOF; the loss count is 20,000; no overflowed completed take starts capture. The open-ending variant adds one still-open take, counts its one lost event, links it once and interrupts it at EOF.
- The four regression cases fail against f6e69e0 and pass with the fix. Baseline source was extracted into ignored `.venv/base-source`; logs and scratch stay inside the worktree.
- Focused camera/PTZ/lifecycle verification: 77 passed. The existing slow-zero responsiveness, full manual queue/final snapshot, camera exit before EOF and manual starting tests are included.

## Verify with
```bash
mkdir -p .venv/task-tmp
TMPDIR="$PWD/.venv/task-tmp" .venv/bin/ruff check . && TMPDIR="$PWD/.venv/task-tmp" .venv/bin/pytest
git diff --check
git diff --stat origin/main...HEAD
```

## Initial verification output
First full run: Ruff clean; 925 passed, 309 skipped in 229.24s. Final verification after orch-deslop:

```text
$ TMPDIR="$PWD/.venv/task-tmp" .venv/bin/ruff check . && TMPDIR="$PWD/.venv/task-tmp" .venv/bin/pytest
All checks passed!
================= 925 passed, 309 skipped in 226.87s (0:03:46) =================
```

`git diff --check` passed. Skips are environment-dependent optional capabilities; no hardware qualification was attempted.

Orch-deslop reviewed the code diff, tests and return prose. Cancellation clears obsolete hold guards; the hold docstring states its nonblocking dispatch contract. The regression explicitly checks the speed is pending before disconnect. No new I/O or write limiter was added.

## Known gotchas
GBrain consulted: `projects/visualz-camera-api-0027-t3`. Physical movement and media timing still require hardware qualification; this task uses fake hardware. A speed already committed by the claim cannot be recalled; disconnect cancels pending writes and the existing dead-man stops active motion off the event loop.

## Open questions
None for this software scope. Lead performs independent review and handles the ledger and merge.

## Follow-ups
The existing `PTZController._condition` spans device I/O: `_run` holds it around `tick`, which calls `_write`; read and stop paths also use it across ioctls. This PR leaves that serialization unchanged, as the lead requested. Track a separate suggestion to separate state locking from device I/O; the new per-connection claim condition contains no I/O.

## Receiver ack
Lead acknowledges through the ledger.

## Return
- **Outcome:** done; ready for independent review.
- **For GBrain (lead to promote):** pending holds need cancellation checked at PTZ dispatch, and overflow bookkeeping needs a bound as well as its event queue.

## Fix round 1
- **Review:** [r1](https://github.com/pepperhorn/visualz/pull/55#pullrequestreview-6184481504), reviewed head `a75d8da305a77ee461810e57af6d12fabc6ad199`.
- **Cause:** the old callback read cancellation before checking the deadline. Disconnect could set the Event during that evaluation, leaving a stale successful result.
- **Fix:** `HoldCancellation.claim` and `set` share a short per-connection condition. The claim evaluates the flag and deadline and returns its committed decision under the condition. The hardware write runs after that condition is released. The controller's existing I/O condition and limiter are unchanged. Overflow code is unchanged.
- **Regression:** a real aiohttp socket and normal autostart PTZ worker with production monotonic time are gated after the cancellation read and before deadline evaluation. The socket closes at that point. Instrumenting condition entry releases dispatch when cancellation attempts the claim condition. The old Event-only code cancels immediately, producing `flag → cancel requested → cancelled → deadline → write`; the test fails on that order at `a75d8da`. The fixed code commits before cancellation completes. The fake ioctl waits until cancellation completes, asserts the claim condition is free, then writes the already-committed speed. The dead-man follows it with zero. Existing pre-submission and pending-speed tests cover cancellation winning before commitment. Events gate the interleaving; no sleep determines it.
- **Focused verification:** 78 camera, PTZ and lifecycle tests passed, including the new regression and existing slow-stop responsiveness and seeded oracle.
- **Full verification / orch-deslop:** first full run passed: Ruff clean; 926 passed, 309 skipped in 221.11s. Cleanup tightened the test gate so the lock assertion runs after cancellation releases the condition, avoiding an assertion racing with the cancellation thread. Final verification passed:

```text
$ TMPDIR="$PWD/.venv/task-tmp" .venv/bin/ruff check . && TMPDIR="$PWD/.venv/task-tmp" .venv/bin/pytest
All checks passed!
================= 926 passed, 309 skipped in 215.75s (0:03:35) =================
```

`git diff --check` passed. Only the two camera implementation files, the camera API regression test and this return handoff changed in fix round 1.

## Fix round 2
- **Review:** [r2](https://github.com/pepperhorn/visualz/pull/55#pullrequestreview-6184674573), reviewed head `89d3fc1437c1a859aca48814ecf7ed1c81588459`. PTZ was confirmed fixed; this round changes no PTZ code.
- **Cause:** folding a window gap into a pending overflow summary and then retaining events ended that interval without revising its cached open take. A partial drain could free event slots while leaving that summary queued.
- **Fix:** clear a pending summary's open take if a Stop for it was newly received, or the first newly received event belongs to another take. A later take proves the cached take ended even when its Stop rolled out of the recorder window. Track references to queued summaries for the current recorder session, so this also works across manual/link markers without scanning the event backlog. Remove a reference under the inbox lock when the worker claims its summary, and clear the index on session change. References are one-for-one with queued summaries; no new inbox markers are added. Event ordering, overflow bounds and loss counting are unchanged.
- **Regressions:** fill the default 4,096-event cap with 2,048 completed takes, overflow the next Start, then Stop it and complete 0, 1 or 33 additional takes without delivery. Drain the session marker and first pair to free two slots, deliver the idle snapshot and EOF. Each case runs with and without a queued manual Stop separating the summary and later events. All six cases assert the old summary cannot start capture for that ended take and that its reference is released after drain. In the reviewer's 33-take case, the first retained event is T2051's Start and exactly 66 events are lost. The tests also bound the inbox and check capture calls.
- **Oracle:** preserve the original 3,000 seeded random sequences, then add a partial-drain boundary to eligible small-cap sequences, alternating retained Stop, another completed take, and 33 takes that roll the cached Stop out of the window. Assert the cached ended take is absent from pending open summaries before shutdown. Half of the injected cases queue a manual Stop between the summary and later receipt. The receipt model derives pending current-session summaries from its ordered items and invalidates them from new events. Coverage must exceed 100 partial-drain cases, 100 rolled-Stop cases and 100 cases with an intervening manual command; all previous coverage thresholds remain.
- **Baseline evidence:** all six default-cap cases and the extended oracle fail on `89d3fc1`; the new cases pass after the fix. The focused camera/PTZ/lifecycle suite passed: 84 tests.
- **Full verification / orch-deslop:** first full run passed: Ruff clean; 932 passed, 309 skipped in 234.18s. Reviewed the implementation, regression tests and prose; no further cleanup was needed. Final full verification passed:

```text
$ TMPDIR="$PWD/.venv/task-tmp" .venv/bin/ruff check . && TMPDIR="$PWD/.venv/task-tmp" .venv/bin/pytest
All checks passed!
================= 932 passed, 309 skipped in 225.72s (0:03:45) =================
```

`git diff --check` passed. Fix round 2 changes only `visualz/camera/service.py`, `tests/camera/test_take_lifecycle.py` and this return handoff.
