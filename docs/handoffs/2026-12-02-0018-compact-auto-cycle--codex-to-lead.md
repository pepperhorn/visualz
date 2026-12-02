# Handoff: 0018 — Compact Live Auto-cycle (Codex → lead)

- **Date:** 2026-12-02 · **Type:** return · **Ledger:** 0018
- **Branch:** `orch/0018-compact-auto-cycle`
- **Worktree:** `/home/t3box/.t3/worktrees/visualz/t3-4cf8545e-1de551fe9ad85a50`
- **Base commit:** `13accd4` · **Port:** 5380 (no server left running)
- **Status:** closed · **Outcome:** done

## Goal and context

Flatten Live Auto-cycle into one surface with compact sequence rows, preserving save behavior. See the [approved quick dispatch](2026-12-02-0018-compact-auto-cycle--lead-to-codex.md) and [prior layout split](2026-12-02-0017-t1-layout-only--lead-to-codex.md). No separate spec or plan for this quick item.

## Scope and owned files

Changed `web/index.html`, `tests/web/test_phone_layout.py`, and 0018 handoffs. Generic forms, Look, overlays, transport, schemas, request paths, backend and dependencies remain outside scope. No Pi access, merge, watch or child work.

## Acceptance and changes

- One Live disclosure surface; retained a borderless Modes fieldset for its semantic grouping.
- Enable, trigger, interval, shuffle and fade retain schema-generated inputs. Exact numeric entry sits beside its label; sliders retain accessible values without a second visible readout.
- Each sequence row has a one-based label, mode selector, and 44 px remove/move controls. Add mode uses the existing first-unused-mode behavior.
- Chromium checks cover 360 × 915, 412 × 915, 1280 × 915, 360 × 568 and 412 × 640: no horizontal overflow, aligned mode controls, keyboard hit points clear of sticky navigation/footer, and touch Add mode on phone.
- Tests assert committed state after enable/disable, both trigger units, interval and fade exact entry, fade slider, shuffle and mode selection/add/remove/reorder.

## Verification

```bash
.venv/bin/ruff check .
xvfb-run -a .venv/bin/pytest
VISUALZ_LAYOUT_ARTIFACTS=/tmp/visualz-0018-artifacts xvfb-run -a .venv/bin/pytest tests/web/test_phone_layout.py -k compact -q
PLAYWRIGHT_BROWSERS_PATH=/tmp/visualz-0018-no-browser .venv/bin/pytest tests/web/test_phone_layout.py -k compact -q
git diff --check
git diff --stat main...HEAD
```

Focused Chromium: `5 passed, 21 deselected`. Optional-browser simulation: `5 skipped, 21 deselected`. Full-suite results recorded below after cleanup. Screenshots: `/tmp/visualz-0018-artifacts/compact-auto-cycle-{360,412,1280}.png`; phone artifacts show the short viewports. Inspected the 360 px render.

## Decisions made and known gotchas

Reused `inputField` and its existing handlers for every control, including array operations. Only the Live caller adapts mode labels/actions and applies scoped CSS; shared save ordering, unit/race guards and duration limits remain intact. No ADR needed.

GBrain read: `projects/visualz-phone-layout-pr-22`, `projects/visualz-fractional-sliders-pr-14`, and `projects/visualz-web-controls-pr-9`. Preserve authored interval units and existing action paths.

## Open questions and follow-ups

None. Lead should arrange review of the exact returned head. No GBrain write performed.

## Cleanup

Ran orch-deslop on the code diff and return/PR prose. Removed a repeated scoped CSS block and wrapped the mode-label code to match the surrounding style. Re-ran Ruff, the full Chromium/Xvfb suite and diff checks after cleanup.

Final verification output:

```text
All checks passed!
453 passed, 1 warning in 146.33s (0:02:26)
```

The warning is pygame's `pkg_resources` deprecation. Initial full verification also passed all 453 tests. Diff checks passed; only the owned HTML, regression test and 0018 handoffs changed. The PR URL is recorded below after creation.

- **PR:** https://github.com/pepperhorn/visualz/pull/23 (draft)
- **Implementation commit:** `99ad801`; the subsequent handoff-only commit records this PR. Use the exact final head reported to the lead for review.
