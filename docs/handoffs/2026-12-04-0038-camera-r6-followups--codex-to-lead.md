# Handoff: 0038 — Camera r6 follow-ups (codex → lead)

- **Date:** 2026-12-04
- **Type:** return
- **Ledger:** 0038 (quick)
- **PR:** https://github.com/pepperhorn/visualz/pull/55 (draft)
- **Implementation:** 2817125 (acknowledgement b126607)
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
- Each connection has a cancellation Event. Disconnect sets it without acquiring the PTZ condition or performing device I/O. Holds carry a guard into PTZ's per-axis pending writes; the worker evaluates it under its condition immediately before committing each write. The guard also checks hold expiry. The existing 20 Hz limiter remains the only limiter. This additive `ptz.py` change was explicitly approved by the lead during implementation.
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

## Verification output
First full run: Ruff clean; 925 passed, 309 skipped in 229.24s. Final verification after orch-deslop:

```text
$ TMPDIR="$PWD/.venv/task-tmp" .venv/bin/ruff check . && TMPDIR="$PWD/.venv/task-tmp" .venv/bin/pytest
All checks passed!
================= 925 passed, 309 skipped in 226.87s (0:03:46) =================
```

`git diff --check` passed. Skips are environment-dependent optional capabilities; no hardware qualification was attempted.

Orch-deslop reviewed the code diff, tests and return prose. Cancellation clears obsolete hold guards; the hold docstring states its nonblocking dispatch contract. The regression explicitly checks the speed is pending before disconnect. No new I/O or write limiter was added.

## Known gotchas
GBrain consulted: `projects/visualz-camera-api-0027-t3`. Physical movement and media timing still require hardware qualification; this task uses fake hardware. A speed already committed to an ioctl cannot be recalled; disconnect cancels pending writes and the existing dead-man stops active motion off the event loop.

## Open questions and follow-ups
None for this software scope. Lead performs independent review and handles the ledger and merge.

## Receiver ack
Lead acknowledges through the ledger.

## Return
- **Outcome:** done; ready for independent review.
- **For GBrain (lead to promote):** pending holds need cancellation checked at PTZ dispatch, and overflow bookkeeping needs a bound as well as its event queue.
