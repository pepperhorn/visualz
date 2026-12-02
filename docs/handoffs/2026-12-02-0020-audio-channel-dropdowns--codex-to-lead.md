# Handoff: 0020 — Audio channel dropdowns (codex → lead)

- Date: 2026-12-02 · Type: return · Ledger: 0020 (quick; no spec or plan)
- Branch: `orch/0020-audio-channel-dropdowns`
- Worktree: `/home/t3box/.t3/worktrees/visualz/t3-20fb0ad4-571ebaed49b96739`
- Base commit: `06cd34f` (includes 0019 merge `5721263`)
- Port: 5400 (temporary off-device preview only)
- Status: closed · Outcome: done
- Implementation commit: `ee78811eeaa3be294ace1dbaa8a555d242a67c61`
- PR: https://github.com/pepperhorn/visualz/pull/26 (draft)

## Goal and scope

Implement the [dispatch brief](2026-12-02-0020-audio-channel-dropdowns--lead-to-codex.md): native Left/Right Audio dropdowns with one-based USB slots and unchanged zero-based persistence. Owned files: `web/index.html`, focused browser tests in `tests/web/test_review_regressions.py`, and 0020 handoffs. No backend, schema, discovery, hardware, deployment, merge or child work.

## Acceptance criteria and changes

- Left/Right options use only the selected device's positive integer `channels` count, capped by schema bounds.
- Unknown, absent or invalid metadata uses schema bounds (currently USB 1–256); automatic selection does not assume which device is active.
- Existing unavailable saved slots remain visible in a disabled option. Metadata changes, remote updates, reload and reconnect do not reset or write them. Returning device capacity restores the regular option.
- Selecting USB 32 sends `{"settings":{"audio":{"left_channel":31}}}` through the existing save path. Device changes save only `device`.
- Hint explains that mixer USB routing determines each slot's signal. No physical strip names are invented.

## Verification

```bash
.venv/bin/ruff check .
xvfb-run -a .venv/bin/pytest -q
git diff --check
```

Final post-deslop output:

```text
All checks passed!
471 passed, 1 warning in 172.66s (0:02:52)
git diff --check: clean
```

The warning is pygame importing deprecated `pkg_resources`. Focused Chromium checks also passed: `14 passed, 17 deselected in 14.82s`. The full run includes capacity restoration, remote unavailable updates and upstream quick regressions for overlay toggle/fades, fractional controls, phone layout and Live palettes.

Shared T3 browser at localhost:5400 reported 32 options for both selects. Selecting USB 32 persisted `left_channel: 31` and displayed Changes saved. Automated browser tests inspect actual PATCH payloads and stored state, including no extra writes during metadata updates/reload/reconnect. Preview tab closed; temporary server stopped before return.

## Decisions made / known gotchas

- Reused generic select/save handling with numeric option values; one-based numbering exists only in labels.
- The capacity-restoration regression exposed select reconciliation losing the intended value when moving options from a fresh select. Capture that value before reconciling children so capacity changes and remote saved unavailable values remain selected. This shared form correction is required by the dropdown behavior.
- Disabled unavailable options preserve the current state while preventing re-selection after choosing a valid slot.
- GBrain pages read: Visualz recorder first X32 hardware test; Visualz stage engine merged; Visualz recorder installer merged. Hardware qualification is separate from these off-device UI checks.
- orch-deslop: reviewed the full branch diff and prose, removed obsolete numeric-offset handling, matched surrounding formatting, and reran verification.

## Open questions and follow-ups

None. Lead should arrange a fresh review of the exact pushed head. Pi installation and live USB routing validation remain outside this task.
