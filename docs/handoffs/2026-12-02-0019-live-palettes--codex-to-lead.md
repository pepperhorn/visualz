# Handoff: 0019 — Live palettes (codex → lead)

- **Date:** 2026-12-02 · **Type:** return · **Ledger:** 0019
- **Spec:** [0019](../specs/0019-live-palettes.md) · **Plan:** [0019](../plans/0019-live-palettes.md)
- **Dispatch:** [lead-to-codex](2026-12-02-0019-live-palettes--lead-to-codex.md)
- **Branch:** `orch/0019-live-palettes`
- **Worktree:** `/home/t3box/.t3/worktrees/visualz/t3-9540d0ec-5169689bf2b81e18`
- **Base:** `b15a981` · **Port:** 5390 (no persistent server)
- **PR:** https://github.com/pepperhorn/visualz/pull/25 · **Status:** ready for review

## Goal and outcome

Implement compact Live palette selection and twelve new presets for fresh and existing installs, preserving custom palettes, selected look and cue behavior. Implementation and verification complete. Ready for independent review.

## Scope and owned files

In scope: palette block in `web/index.html`, `visualz/schema/{__init__.py,defaults.json,migrations.py,palettes.json}`, palette state tests, retained picker browser tests and task handoffs. Tests changed: `tests/state/{test_store.py,test_palettes.py}`, `tests/web/{test_browser.py,test_phone_layout.py}`.

Out of scope: mode registration/catalog, Auto-cycle, cue sequencing, dependencies, transport, Pi deployment, merge and watchers. No changes to those controls or behavior.

## Acceptance criteria

- Compact selector and swatches on Live beside modes, before slides; custom palette editor remains in Look Advanced.
- Exactly twelve new valid, distinct ramps; Neon, Sunset and Ice retained.
- Fresh and unversioned/version-1 installs get presets; existing names and active selection win.
- Version-2 state is stable across restarts; edited and intentionally removed presets stay changed.
- Chromium verifies selection, committed state, swatches, reload and editor access at 360 and 412 px; existing scene and reconnect assertions retained.

## Verify with

```bash
.venv/bin/ruff check .
git diff --check
VISUALZ_LAYOUT_ARTIFACTS=/tmp/visualz-0019-layout xvfb-run -a .venv/bin/pytest -q
```

Final output after orch-deslop:

```text
All checks passed!
git diff --check: clean
459 passed, 1 warning in 155.31s (0:02:35)
```

The warning is the existing pygame/pkg_resources deprecation. No skips.

## Decisions made

- Use the existing versioned migration system: version 1 → 2 installs presets using `setdefault`, so a custom palette with an identical, case-sensitive name is never overwritten or renamed. A collision counts as handled; removing it later does not install the skipped preset.
- Keep twelve ramps in one packaged JSON source, shared by fresh defaults and migration. Four stops per ramp range from dark bases to light highlights. Warm: Amber Glow, Ember, Rose Garden, Desert Dawn; cool: Deep Ocean, Northern Lights, Lavender Mist, Forest Light; monochrome: Silver Screen and Sepia; high-energy: Acid Pop and Electric Blue.
- Selection uses the unchanged `inputField` / `setField` save path. Removed the quick picker from Look and its redundant heading from Live for a compact two-row card. No scene capture or cue ordering changes.
- No recurring install hook or external marker: the persisted version prevents deleted presets from reappearing and travels with state backups. Re-importing pre-upgrade version-1 state intentionally runs installation again.

## Upgrade and rollback evidence

State tests cover unversioned and version-1 snapshots with a custom active palette, a name collision, saved scene and now-playing data; everything except additive presets/version is unchanged. The first upgrade flush retains the pre-upgrade state in `state.json.bak`. Fresh installation, subsequent restart, removal, edits and repeated restarts are covered.

A temporary archive of base `b15a981` was used to create legacy state, upgrade it with this branch, and run the legacy loader again. Legacy migration rejects version 2. Restoring the pre-upgrade state before starting the old Store preserved active Ice and the song without recovery/quarantine. Output: `Rollback verified: legacy rejects v2; restoring pre-upgrade backup preserves active palette and song.`

**Rollout implication:** this backend change needs a service restart and state upgrade. Retain a separate pre-upgrade backup for rollback; the rotating `.bak` can become version 2 on the next flush. Do not start old code directly against upgraded state: its recovery path rejects/quarantines version 2 and can fall back to defaults when no compatible backup exists. A code-only rollback is insufficient. No Pi action was taken.

## Cleanup and verification notes

Orch-deslop reviewed code and prose; removed a redundant test copy/assertion, formatted the new test and kept the existing form helpers. Phone screenshots: `/tmp/visualz-0019-layout/live-palettes-{360,412}.png`; both screenshots visually inspected. Early test fixtures used too few palette stops and were corrected to the existing four-stop contract. A duplicate accessibility label found while compacting the card was corrected before final verification.

GBrain page used: `projects/visualz-phone-layout-pr-22`. GBrain code_callers/code_blast are unavailable to remote agents (permission_denied); local references were read instead. No GBrain writes.

## Open questions and follow-ups

No implementation questions. Lead owns exact-head independent review, rollout timing, pre-upgrade backup and any Pi verification. No out-of-scope issues found.

For GBrain: versioned additive preset migration preserves deliberate removals; rollback must restore compatible state before starting the older application.
