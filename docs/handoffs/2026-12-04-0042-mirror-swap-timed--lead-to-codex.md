# Handoff: 0042 — `--frame-timing` crashes the stage: StageMirror.swap drops `timed` (lead → codex)

- **Date:** 2026-12-04
- **Type:** quick (regression on main)
- **Ledger:** 0042 (regression from 0040 #57 combined with 0034-t1 #44)
- **Branch:** orch/0042-mirror-swap-timed · **Worktree:** created by T3
- **Base commit:** current main (22dc15b or later)
- **Port (if running a server):** 5620
- **Status:** open

## Goal
On videopc, starting the stage with `--frame-timing` crashed right away and looped in a systemd restart:

```
visualz: StageMirror.swap() got an unexpected keyword argument 'timed'
```

- `StageMirror.__init__` (`visualz/render/mirror.py:75–94`) replaces `context.swap` with its own `swap(self)`, which takes no arguments and returns `None`.
- #57 made the render loop call `context.swap(timed=True)` and unpack its return value `(flipped_at, sampled_at)` (`visualz/__main__.py:176`). `Context.swap(self, *, timed=False)` is at `visualz/gl/__init__.py:128`.
- Each PR passed its own tests. No test runs the timed loop with the mirror wrapper installed.

The stage is back up on videopc without the flag. Fix the wrapper so frame timing works with the mirror installed.

## Scope
- `StageMirror.swap` must accept and forward the swap keyword arguments, `timed` included, to the original swap on every path:
  - the no-demand path
  - the readback-failure path
  - the normal capture path
- It must also return the original swap's return value on every path.
- **Measurement accuracy:** when a mirror capture happens, the readback/downscale runs before the flip. That time must count as pre-flip work, not be hidden. With `timed=True` the flip timestamp comes from the original swap, so the mirror's readback should land in the preceding interval naturally. Confirm this and note it.
- **Regression tests:**
  - the timed loop path (or `context.swap(timed=True)`) through a `StageMirror`-wrapped fake context, with and without mirror demand, and on readback failure: it returns the tuple and doesn't crash
  - an untimed call still works

## Files you own
`visualz/render/mirror.py`, new tests under `tests/` (for example `tests/render/test_mirror_swap_timed.py`), and your own 0042 handoff files.

## Acceptance criteria
- [ ] `context.swap(timed=True)` through the mirror wrapper returns `(flipped_at, sampled_at)` on all three paths.
- [ ] Existing mirror tests and frame-timing tests pass.
- [ ] `ruff check . && pytest` pass.

## Verify with
```bash
python3.11 -m venv .venv && .venv/bin/pip install -e '.[dev]'
.venv/bin/ruff check . && .venv/bin/pytest
```
Keep scratch files in the worktree, not /tmp, because /tmp has a small quota. After merge the lead re-enables `--frame-timing` on videopc.

---
## Receiver ack

2026-12-04, Codex (gpt-6.1-sol): I will preserve swap keyword arguments and
return values through idle, capture, and failure paths, with regression tests
through the installed context wrapper. I will keep capture order unchanged and
check timestamp attribution: downscale is before swap, pixel read is after swap.
Only the owned mirror module, new tests, and 0042 handoffs will change. No open
questions. GBrain search found no matching mirror/timing guidance; unrelated
catalog and scene release excerpts were not used.

---
## Return (implementer → lead; write as …--codex-to-lead.md)
