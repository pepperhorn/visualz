# Handoff: 0023-t2 — Visual mode catalog (codex → lead)

- **Date:** 2026-12-02 · **Type:** return · **Ledger:** 0023
- **Spec:** [Five visual modes](../specs/0023-five-visual-modes.md)
- **Plan:** [T2](../plans/0023-five-visual-modes.md)
- **Dispatch / receiver ack:** [T2 brief](2026-12-02-0023-t2-visual-mode-catalog--lead-to-codex.md)
- **Branch:** `orch/0023-t2-visual-mode-catalog`
- **Worktree:** `/home/t3box/.t3/worktrees/visualz/t3-481e7482-ca9fdbbadac35a06`
- **Base commit:** `8080b4e` (includes renderer `359abe7` and palette `5721263`)
- **Port:** 5432 (no server started)
- **PR:** https://github.com/pepperhorn/visualz/pull/29
- **Status:** closed · **Outcome:** done; independent exact-head review remains with lead

## Goal and outcome

Expose Spectrum Grid, Oscilloscope, Star Tunnel, Ribbons and Beat Mosaic in Live and optional Auto-cycle choices. All thirteen catalog modes use the existing state patch and scene cue paths. Existing active mode, configured sequence and custom settings survive upgrade.

## Scope and files owned

In scope: `visualz/schema/defaults.json`, `visualz/schema/migrations.py`, `web/index.html`, `tests/state/test_visual_modes.py`, `tests/web/test_phone_layout.py`, and T2 handoffs. Out of scope: renderer, audio capture, new endpoints, other docs, ledger, Pi, deployment, merging, watches and child work. Only owned files changed.

## Acceptance criteria

- [x] Fresh installs contain thirteen modes; plasma remains active and Auto-cycle remains disabled with plasma/kaleido.
- [x] Unversioned, version 1 and palette-aware version 2 stores gain only missing new mode entries; existing custom mode values survive.
- [x] Upgrade preserves active scene/mode, Auto-cycle ordering/options, saved scenes, look and custom palettes; version 2 deleted palettes stay deleted.
- [x] One-time migration leaves later mode removals/edits intact; every new mode and parameters persist through restart.
- [x] Thirteen distinct compact Live tile backgrounds, four rows, at least 44px hit targets; phone checks cover 320, 360 and 412px widths.
- [x] Browser selects all thirteen keys, reloads the selection, saves/recalls Mosaic with Take live, and selects all five new Auto-cycle options without changing the active visual.
- [x] Ruff, real GL/GLES 2.0 and full Chromium/Xvfb suite; diff and orch-deslop reviewed.

## Verify with

```bash
.venv/bin/ruff check .
MESA_GLES_VERSION_OVERRIDE=2.0 xvfb-run -n 234 .venv/bin/pytest tests/render -q -rs
xvfb-run -n 233 .venv/bin/pytest -q -rs
git diff --check
git diff --stat main...HEAD
```

## Verification output

Initial verification: Ruff `All checks passed!`; forced GLES 2.0 `67 passed, 1 warning in 13.74s`; full Chromium/Xvfb `546 passed, 1 warning in 298.22s (0:04:58)`, no skips. Chromium version `159.0.8154.6`. The warning is pygame's existing `pkg_resources` deprecation.

orch-deslop reviewed the complete branch diff plus uncommitted files, PR prose and this return. No redundant checks, casts, comments or out-of-scope edits required removal. Final post-deslop verification: Ruff `All checks passed!`; forced GLES 2.0 `67 passed, 1 warning in 16.68s`; full Chromium/Xvfb `546 passed, 1 warning in 303.73s (0:05:03)`, no skips. `git diff --check` passed.

## Decisions made

State version advances from 2 to 3. The ordered load migration uses `setdefault` for the five new keys and copies fresh per-mode defaults. It does not alter Auto-cycle lists or rewrite scenes. This follows palette installation's one-time migration model and preserves later catalog edits. No JSON settings/scene contract restriction or new endpoint is needed because mode identifiers are already open.

Tile labels retain the existing renderer keys. New CSS backgrounds distinguish the modes without image files or animation. Shared tile padding is reduced, with wrapping for long labels; the expanded grid stays within 280px in the existing layout tests. Existing Auto-cycle controls consume the same state catalog and need no new UI logic.

## Restart, backup and rollback

The service must restart with the new code to load the catalog migration and renderers. Refresh control clients after restart. HTML replacement alone cannot install catalog entries in an already-running Store.

Before rollout, download and retain a full pre-upgrade show backup off-device; see [backup guide](../guides/backup.md). First migration flush preserves original state in `state.json.bak`, as tested, but this is a rotating single backup and later flushes/restarts can replace it. It is not a durable rollback copy. New show backups record schema version 3 and all catalog settings.

Older code supports only version 2 and will reject/quarantine version 3 state, potentially recovering defaults. To roll back safely, stop the service, preserve the upgraded data separately, restore the full pre-upgrade backup into an empty data directory with compatible older code, and restart. Do not just deploy old code over migrated data or manually lower the version field. Old compatible scene documents remain unchanged by migration; scenes created with new modes need this renderer version for their intended output.

## Known gotchas / GBrain

Read `projects/visualz-stage-engine-pr-12` and `projects/visualz-phone-layout-pr-22`. Physical Pi qualification is separate from Mesa/Xvfb verification. No Pi access or performance claim; the new choices are optional and were not appended to show sequences. No GBrain writes.

## Open questions and follow-ups

No implementation questions. Lead: arrange independent review of the exact PR head, then perform the planned Pi benchmark and rollout. No child, merge or watch work was started. No out-of-scope issues found. No additional GBrain write-back suggested.

## Commits and exact-head return

`f638d63` acknowledges the dispatch; `90f98fd` contains the verified implementation and return. This final documentation commit records the draft PR URL. Code and tests match the final verification above; the T3 task return reports the exact pushed head. Review and host checks remain for the lead; no watch was started.
