# Handoff: 0017-t1 — Phone layout split (Codex → lead)

- **Date:** 2026-12-02 · **Type:** return · **Ledger:** 0017
- **Spec/audit:** [0017](../specs/0017-phone-ui-mockup-alignment.md) · **Plan:** [T1](../plans/0017-phone-ui-mockup-alignment.md)
- **Dispatch:** [original scope and acknowledgements](2026-12-02-0017-t1-phone-live-look--lead-to-codex.md)
- **Approved narrowed scope:** [layout-only addendum at cff4fba](https://github.com/pepperhorn/visualz/blob/cff4fba/docs/handoffs/2026-12-02-0017-t1-layout-only--lead-to-codex.md)
- **Branch:** `orch/0017-t1-phone-live-look`
- **Worktree:** `/home/t3box/.t3/worktrees/visualz/t3-815b2c39-0dfe225b1e48d347`
- **PR:** https://github.com/pepperhorn/visualz/pull/22 (draft)
- **Original base:** `2094a1c` · **Deployed comparison:** `671b64b`
- **Prior review head:** `10ca310837124375b3aa1ca4a00897e3873451c7`
- **Status:** implementation complete; exact-head review pending
- **Port:** 5371 if a manual dev server is needed; none remains running

## Goal and scope

Deliver the approved layout-only split: compact phone navigation, recognizable static mode art, early overlay tiles, real audio meter and one-based USB slots, direct Look style choices and common controls, and usable keyboard focus on short screens. Keep the deployed action and capture behavior. Broader scene ordering is deferred by the user.

Owned files: `web/index.html`, `tests/web/test_phone_layout.py`, and T1 handoffs. No backend, API, schema, dependency, font picker, overlay editor overhaul, recorder, deployment or Pi changes. The ledger remains lead-owned.

## Final behavior and acceptance

- Eight modes occupy two rows with local static CSS art. Three-column overlay thumbnails precede Now playing and auto-cycle details. Live uses the existing runtime audio level and labels configured slots as USB inputs 1/2, 17/18, etc., without guessed mixer names.
- Previous, Next, Clear and Blackout remain in a fixed single row at 360 px. Clear keeps its full accessible name. Existing overlay pending-state, conditional-clear and animation behavior is preserved.
- Look has Pixel/Halftone/Off choices, selected palette swatches, common controls and exact numeric entry. Contrast, halftone, theme, palettes, mode parameters and source settings remain available in a disclosure.
- **Scene recall and Save current scene remain on Scenes.** The new Look scene shortcuts were removed. Look explains “Recall and save scenes on the Scenes page. On phones, open More → Scenes.” Its Open Scenes button only navigates. This is the approved narrowing of A3; it avoids adding the dirty-input shortcut race without changing the deployed scene behavior.
- Phone navigation exposes Live, Look, Overlays and More; More contains Audio, Scenes, Assets and System. Desktop exposes all pages. More and settings disclosures start expanded, can be collapsed, and retain session state across renders.
- Root scroll padding reserves the measured navigation/More and footer heights. At 360×568 and 412×640, keyboard-focused overlay tiles and Auto-cycle have directly hit-testable centers. A selected mode has a distinct white 3 px focus ring at 4 px offset, returning to its lime selected outline after Tab moves away.

## Action parity and removed behavior

[Exact R3 review 6147406888](https://github.com/pepperhorn/visualz/pull/22#pullrequestreview-6147406888) documented the offline replay, unrelated-save stalls, and source-selection races introduced by the new ordering paths. The user chose this split instead of expanding the scene-ordering work.

Removed `orderedAction`, `recallScene`, scene-field patch classification, delayed scene snapshot reads, queued resource deletion and queued backup initiation. Restored the deployed `patch`, `create`, collection actions, and native backup callback from `671b64b`. The existing autosave `edit`/save-tail implementation is unchanged. One-off source comparison confirmed those function blocks and backup callback are identical to the comparison release; the remaining HTML diff contains layout, rendering and navigation changes.

| Flow compared in real Chromium | Result on deployed HTML and revised HTML |
|---|---|
| Hold Band PATCH; select Prism | Mode PATCH commits while the unrelated save remains held. |
| Close websocket with Band PATCH held; click Prism offline; reconnect and fail Band save | Disconnected click reports an error and is not replayed after reconnect. Plasma remains live. |
| Blackout while Band save is held | Commits immediately through the existing independent path. |
| Native System backup while Band save is held | ZIP starts without waiting; its payload contains committed Prism/Blackout and excludes the uncommitted Band draft. |
| Use as kaleido source; delete that asset while Band save is held | Source PATCH commits; DELETE returns 400 because the asset is referenced, and the asset remains stored. |
| Select a new populated gallery set; Next picture while Band save is held | Runtime command queue executes Next against the newly committed set. Both old and new sets contain two items. |

The parity fixture serves each HTML revision over real HTTP using the same backend code and isolated stores. It loads the historical HTML with `git show 671b64b:web/index.html`, so that Git object is required to reproduce the comparison. The gallery probe drains the real runtime command queue and records the committed set seen by its handler; it does not emulate a browser-side source selection.

## Verification and artifacts

```bash
.venv/bin/ruff check .
xvfb-run -a .venv/bin/pytest -q
git diff --check
# 14 retained layout/accessibility cases and 6 deployed-flow parity cases:
VISUALZ_LAYOUT_ARTIFACTS=/tmp/visualz-0017-split-layout xvfb-run -a .venv/bin/pytest tests/web/test_phone_layout.py -q
```

Scoped run: **20 passed in 28.43 s**. Covers 360/412/1280 px, short-phone hit testing, selected/focus states, exact brightness 1.23456, palette/scene navigation, multi-client drafts and native backup. Broader queue/capture tests from the abandoned implementation were removed; they are not requirements of this split.

Post-deslop full verification:

```text
.venv/bin/ruff check .: All checks passed!
xvfb-run -a .venv/bin/pytest -q: 447 passed, 1 warning in 143.01s (0:02:23)
git diff --check: clean
```

The warning is the existing pygame/pkg_resources deprecation. Final log: `/tmp/visualz-0017-split-verified.log`. Current Live/Look artifacts: `/tmp/visualz-0017-split-layout/live-{360,412,1280}.png` and `look-{360,412,1280}.png`.

## Decisions and limitations

- Existing Scenes request/capture timing is preserved, including any broader ordering limitations of the deployed release. No claim that scene ordering is solved; it remains deferred.
- Static artwork illustrates modes; overlay thumbnails retain the real preview endpoint. No external resources.
- Chromium only. No Safari, physical handset, stage rendering performance, hardware or Pi testing.
- GBrain context read earlier in this task: `projects/visualz-fractional-sliders-pr-14`, `projects/visualz-overlay-tile-release-pr-19`, `projects/visualz-backup-backend-pr-15`, `projects/visualz-system-backup-pr-21`. Repo docs and the approved addendum govern this result.
- Orch-deslop reviewed the narrowed diff and prose. Removed redundant parity-test aliases and aligned the Scenes guidance formatting. Full pre-cleanup suite: 447 passed, one existing pygame warning, in 141.04 s. Final re-verification is recorded above when complete.

## Next step

Independent review of the final pushed head on the same draft PR. No open implementation question. No merge, watch or child work performed.
