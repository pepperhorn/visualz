# Handoff: 0011 — One-based audio channel numbers (Codex → lead)

- **Date:** 2026-12-02
- **Type:** return
- **Ledger:** 0011 (quick; no spec or plan)
- **Branch:** orch/0011-one-based-audio-channels
- **Worktree:** /home/t3box/.t3/worktrees/visualz/t3-140fe8c2-8f59e5a0612a7469
- **PR:** https://github.com/pepperhorn/visualz/pull/13 (draft)
- **Base commit:** 305a18a
- **Implementation commit:** e28c68021ef5eead962f5dbc20e94856d7f03196
- **Port:** 5310 (no persistent server)
- **Status:** closed (PR #13 merged)

## Goal

Display mixer channel numbers starting at 1 while preserving zero-based API and stored indexes. See [dispatch](2026-12-02-0011-one-based-audio-channels--lead-to-codex.md).

## Scope

- **In / files owned:** web/index.html, tests/web/**, task handoffs.
- **Out:** API, settings schema, capture, device channel-count behavior, Pi access, deployment, merge and watches.
- **Do not touch:** ledger and other project docs.

## Acceptance criteria

- [x] Defaults 0 and 1 display as 1 and 2; UI channel 32 saves index 31.
- [x] Displayed channel bounds are 1–256; Audio help uses mixer numbers and the editor has no zero-based hint.
- [x] A simulated 32-channel mixer round-trips edits, remote state updates, navigation and reloads without an extra offset.

## Verify with

```bash
.venv/bin/ruff check .
xvfb-run -a .venv/bin/pytest
```

Playwright 1.65.3 and Chromium installed in this worktree's development environment. Chromium regression runs through the existing phone fixture. No tests skipped.

## Known gotchas / decisions already made

GBrain pages consulted: “Visualz stage engine merged” and “Visualz web controls merged”. Physical Pi qualification remains separate.

The form applies the offset only to settings.audio.left_channel and settings.audio.right_channel. Values in client state stay zero-based. Existing schema bounds 0–255 become displayed bounds 1–256; this task does not add device-specific channel limits. Other numeric fields keep their existing values and limits.

## Open questions

None.

## Return

- **Outcome:** done
- **What changed:** translated channel values and limits at the form boundary, replaced Audio help, removed the stale editor hint, added Chromium regression coverage.
- **Verification output:**

  ```text
  .venv/bin/ruff check .
  All checks passed!
  xvfb-run -a .venv/bin/pytest
  273 passed, 1 warning in 51.72s
  ```

  Initial verification also passed all 273 tests. One intermediate rerun exited 143 without an assertion failure; the complete rerun above passed after cleanup.
- **Decisions made:** no schema migration or ADR needed; conversion belongs at the UI boundary.
- **Orch-deslop:** reviewed code and prose; wrapped the new value assignment to match nearby formatting. No redundant guards or comments introduced.
- **Out-of-scope issues found:** existing pygame pkg_resources deprecation warning.
- **Follow-ups:** lead reviews the exact final PR head. No deployment performed.
- **For GBrain:** no new cross-project gotchas.
