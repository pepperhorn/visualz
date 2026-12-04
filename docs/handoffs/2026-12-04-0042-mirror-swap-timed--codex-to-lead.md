# Handoff: 0042 — preserve timed swaps through StageMirror (codex → lead)

- **Date:** 2026-12-04
- **Type:** return
- **Ledger:** 0042 (quick lane; no separate spec or plan)
- **PR:** https://github.com/pepperhorn/visualz/pull/59 (draft)
- **Implementation commit:** 97d93d6fe2a83d6da022275c2f9fe232dd831087
- **Branch:** orch/0042-mirror-swap-timed
- **Worktree:** /home/t3box/.t3/worktrees/visualz/t3-8b5f473e-2f9fdd79b493e823
- **Port:** 5620 (unused)
- **Status:** closed

## Goal

Allow the stage's frame-timing loop to unpack timestamps from a mirror-wrapped
`context.swap(timed=True)` without crashing.

## Context you need

[Dispatch and receiver ack](2026-12-04-0042-mirror-swap-timed--lead-to-codex.md).
The branch's draft PR links both handoffs and contains the verification output.

## Scope

- **In:** forward all swap keyword arguments and preserve the original return value
  on idle, throttled, capture, failure, and closed-during-swap paths.
- **Out:** timing API changes, capture scheduling changes, deployments, and live measurement.
- **Files owned:** `visualz/render/mirror.py`, new
  `tests/render/test_mirror_swap_timed.py`, and the two 0042 handoff files.
- **Do not touch:** ledger, other docs, and other code or tests.

## Acceptance criteria

- [x] Timed calls through the installed context wrapper return the original tuple
  with demand, without demand, and after downscale or read failures.
- [x] Default and explicit `timed=False` calls preserve untimed behavior.
- [x] Existing mirror and frame-timing tests pass.
- [x] Full verification passed twice, including after orch-deslop.

## Verify with

```bash
python3.11 -m venv .venv && .venv/bin/pip install -e '.[dev]'
.venv/bin/ruff check . && .venv/bin/pytest
```

## Known gotchas / decisions made

The dispatch describes readback as pre-flip work. The implementation already
splits capture: GPU downscale before swap, CPU pixel read after swap. This fix
preserves that order. The original swap supplies both flip and pacing timestamps;
the wrapper does not replace either with its later completion time.

The deterministic FrameTiming regression accounts for 3 ms downscale plus 2 ms
flip under `context.flip`, 1 ms software pacing, and 5 ms post-swap pixel read
under the next interval's `between_frames`. Nothing is hidden from flip intervals.
The downscale cost is included in `context.flip`, not the first four work phases.

GBrain search for visualz mirror/frame timing returned no keyword matches.
Unrelated catalog/scene release excerpts were not used. No GBrain writes.

## Open questions

None.

## Return

- **Outcome:** done
- **What changed:** `StageMirror.swap(**kwargs)` forwards keywords to the saved
  swap and returns its result after capture work, including failure handling.
  Nineteen new test cases cover the wrapper and timing attribution.
- **Verification output:** Python 3.11 editable dev setup passed. Focused mirror
  and timing tests: `54 passed, 2 skipped in 0.60s`. Full verification:

  ```text
  .venv/bin/ruff check . && .venv/bin/pytest
  All checks passed!
  ================= 977 passed, 318 skipped in 205.40s (0:03:25) =================
  ```

  Repeat after orch-deslop (temporary files kept under worktree `.scratch`):

  ```text
  All checks passed!
  ================= 977 passed, 318 skipped in 226.31s (0:03:46) =================
  ```

  Headless run; browser/display-dependent tests remain skipped.
- **Cleanup:** reviewed the full branch diff, new tests, and handoff prose using
  orch-deslop. No cleanup changes needed. Required verification passed again.
- **Out-of-scope issues found:** none.
- **Follow-ups:** lead reviews the draft PR, merges when authorized, then
  re-enables `--frame-timing` on videopc and takes the planned measurements.
- **For GBrain (lead to promote):** wrappers around Context.swap must preserve
  keyword arguments and return values; mirror downscale is pre-flip and pixel
  read is post-swap.
