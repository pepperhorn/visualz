# Handoff: 0021 — Asset thumbnails and names (codex → lead)

- **Date:** 2026-12-02
- **Type:** return
- **Ledger:** 0021 · **Spec:** [0021](../specs/0021-asset-thumbnails-and-names.md) · **Plan:** [0021](../plans/0021-asset-thumbnails-and-names.md)
- **Dispatch:** [lead to codex](2026-12-02-0021-asset-thumbnails-and-names--lead-to-codex.md)
- **Branch:** orch/0021-asset-thumbnails-and-names
- **Worktree:** /home/t3box/.t3/worktrees/visualz/t3-103bbff4-c3f66ebc470dcb28
- **Base commit:** 7929524
- **Port:** 5410 (temporary fixture server stopped after verification)
- **PR:** https://github.com/pepperhorn/visualz/pull/27
- **Status:** open

## Goal and outcome

Images and processed still-image logos in Assets have lazy thumbnails of their processed local file and an editable display name. Picker labels use the display name while file identity stays unchanged. Implementation complete; independent exact-head review remains with the lead.

## Scope

- **Owned files:** web/index.html; visualz/schema/asset.json; visualz/media/__init__.py (reconvert only); tests/server/test_asset_names.py; tests/web/test_asset_library.py; this task's handoffs.
- **In:** image rows, picker label resolution, optional display metadata, reconversion metadata preservation and focused regression coverage.
- **Out:** video previews, bulk renaming, other control layouts, deployment, Pi, merge and child agents.
- **Do not touch:** ledger or other work items.

## Acceptance criteria

- [x] Same-origin processed image URLs, lazy loading and an accessible unavailable-preview fallback.
- [x] Durable names for existing and newly uploaded images; fallback to original name when no display name exists.
- [x] Source, picture-set and overlay pickers display the new name without changing their values or references.
- [x] Original filename, retained original bytes, asset IDs and paths survive rename; reconversion uses the original filename.
- [x] Reload, concurrent draft, second-client updates, invalid-name atomic rejection and backup restore coverage.
- [x] Short-phone Chromium checks at 360×640 and 390×664, plus desktop at 1280×800.
- [x] Ruff, full Xvfb/Chromium suite, diff check and orch-deslop verification recorded below.
- [x] Draft PR opened; final exact head reported in the agent return.

## Verify with

```bash
git diff --check
.venv/bin/ruff check .
xvfb-run -a .venv/bin/pytest
git diff --stat main...HEAD
```

Verification after orch-deslop on implementation commit `653345e` (subsequent changes are handoff documentation only):

```text
git diff --check: clean
ruff check: All checks passed!
524 passed, 1 warning in 193.88s (0:03:13)
```

No skipped tests. The warning is the existing pygame/pkg_resources deprecation. The initial full run also passed all 524 tests. Orch-deslop reviewed the code and prose, formatted the new browser tests and aligned their optional Playwright import with the existing suite; no behavior cleanup was needed. Verification above was rerun after cleanup.

The shared preview browser also checked the real page at 360×640: the thumbnail loaded, the page fit horizontally and the display-name input measured 44px high. The preview tab was closed. Automated Chromium tests exercise focus during a concurrent rename, subsequent edits from a second page, reload, all three picker contexts and missing-image fallback. No physical mobile device, Safari or Pi testing.

## Decisions made / known gotchas

- Add optional `display_name` to the asset contract, requiring a nonblank string of at most 120 characters. Existing records and old backups need no rewrite. Existing asset PATCH and queued field autosave handle writes; no endpoint or form refactor.
- Keep `name` as the original filename. Reconversion copies a display name to its newly generated asset while retaining its existing behavior of leaving live references untouched.
- Same-field concurrent saves follow the existing last-save behavior; incoming broadcasts preserve an active local draft.
- A failed preview remains a fallback until page reload, avoiding repeated requests for an unavailable file.
- Old backups remain readable by this code. Ship HTML and the asset schema together. Older code rejects display-name records despite the unchanged schema version and can quarantine both rotating snapshots after later saves. Rollback must restore a separate pre-upgrade data copy before starting the older code; code-only rollback and rotating backups are insufficient.
- GBrain read: `projects/visualz-phone-layout-pr-22`. Code graph tools returned permission_denied; local callers and reconversion paths were inspected instead. No GBrain writes.
- Browser validation initially exposed a mismatch between JSON Schema's unanchored regex and HTML's whole-value pattern matching; the final shared pattern accepts complete nonblank names.
- Initial full-suite collection found duplicate test module basenames; the browser module was renamed to test_asset_library.py.

## Open questions / follow-ups

None blocking implementation. Lead should arrange independent review of the final head before rollout. No deployment or merge was performed.

## Return

- **Outcome:** done; draft PR #27 awaits independent exact-head review.
- **Commits:** receiver ack `4ca3ac5`; implementation `653345e`; final exact head is reported with the PR return.
- **For GBrain:** display names are separate from original filename metadata; reconversion must continue using `name`.

## Review fix round 1

Review: https://github.com/pepperhorn/visualz/pull/27#pullrequestreview-6150206499 on head `3036a66`.

- Delayed image errors replaced the preview element and shifted the neighboring details subtree during reconciliation. A keyed preview slot now keeps the name field in place while only preview contents change. The regression reproduces the original unintended save, then verifies input identity, focus, draft text and no PATCH until Tab.
- Include processed PNG/JPEG/WebP logo assets alongside images. Manifest-backed logo loops and clips stay outside preview/name editing. A real PNG logo upload verifies thumbnail loading, rename/reload, overlay picker labels and unchanged metadata identity; loop/clip metadata exercises exclusion.
- Exclude asset display names from the shared field's colour-picker inference. Both `#11aacc` and `#11aaccff` remain text without a colour picker after save and reload.
- Original file metadata, references, schema and backup behavior are unchanged by this round.
- Focused Chromium browser suite: 5 passed in 10.18s.
- Full verification before orch-deslop: 526 passed, 1 existing pygame warning in 196.54s.
- Orch-deslop reviewed the branch diff and prose and removed a redundant alternative selector in the still-logo test. No further behavior changes.
- Verification rerun after cleanup:
  ```text
  git diff --check: clean
  ruff check: All checks passed!
  xvfb-run -a .venv/bin/pytest: 526 passed, 1 warning in 197.53s (0:03:17)
  ```
  No skips. Final exact head is reported in the agent return. Only this task's UI, browser tests and return handoff changed in this round. No Pi, merge, watch or child work.

## Review fix round 2

Review: https://github.com/pepperhorn/visualz/pull/27#pullrequestreview-6150414851 on head `29d815f`.

- Reproduced focus loss when a second browser client deleted the asset preceding a focused name input. The keyed row survived, but the shared reconciler moved it before removing the obsolete row, which blurred the input and committed its draft.
- The Assets render path now removes vanished asset rows before reconciliation. Remaining rows already occupy their intended positions, so their inputs stay attached and focused. The shared reconciler is unchanged.
- Added a Chromium regression with two independent browser contexts and real upload/delete controls. The second client uploads a following asset and deletes the preceding and following assets. After each update, the first client retains the same input node, focus and draft text with zero PATCHes and unchanged stored metadata. Intentional Tab produces exactly one PATCH and updates the second client.
- Focused Chromium suite: 6 passed in 13.75s. The new regression failed against the previous head at the focus assertion.
- No changes to file identity, references, reconversion, schema, backup or rollback requirements. HTML/schema must ship together, and older code requires restoration of a separate pre-upgrade data copy.
- Full verification before orch-deslop: 527 passed, 1 existing pygame warning in 198.19s.
- Orch-deslop reviewed the code and prose; no additional cleanup was needed.
- Final verification rerun:
  ```text
  git diff --check: clean
  git diff --check main...HEAD: clean
  ruff check: All checks passed!
  xvfb-run -a .venv/bin/pytest: 527 passed, 1 warning in 197.87s (0:03:17)
  ```
  No skips. Final exact head is reported in the agent return.
- No Pi, merge, watch or child work.
