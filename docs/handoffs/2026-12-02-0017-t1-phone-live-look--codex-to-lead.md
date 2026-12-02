# Handoff: 0017-t1 — Phone layout split (Codex → lead)

- **Date:** 2026-12-02 · **Type:** return · **Ledger:** 0017
- **Spec/audit:** [0017](../specs/0017-phone-ui-mockup-alignment.md) · **Plan:** [T1](../plans/0017-phone-ui-mockup-alignment.md)
- **Dispatch:** [original scope and acknowledgements](2026-12-02-0017-t1-phone-live-look--lead-to-codex.md)
- **Approved narrowed scope:** [layout-only addendum at cff4fba](https://github.com/pepperhorn/visualz/blob/cff4fba/docs/handoffs/2026-12-02-0017-t1-layout-only--lead-to-codex.md)
- **Branch:** `orch/0017-t1-phone-live-look`
- **Worktree:** `/home/t3box/.t3/worktrees/visualz/t3-815b2c39-0dfe225b1e48d347`
- **PR:** https://github.com/pepperhorn/visualz/pull/22 (draft)
- **Original base:** `2094a1c` · **Deployed comparison:** `671b64b`
- **Prior review head:** `fa1bafdf339090c2bed97c8e9c2bbac251cb5d0f`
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

| Retained deployed behavior | Result asserted against the checked-out UI |
|---|---|
| Hold Band PATCH; select Prism | Mode PATCH commits while the unrelated save remains held. |
| Close websocket with Band PATCH held; click Prism offline; reconnect and fail Band save | Disconnected click reports an error and is not replayed after reconnect. Plasma remains live. |
| Blackout while Band save is held | Commits immediately through the existing independent path. |
| Native System backup while Band save is held | ZIP starts without waiting; its payload contains committed Prism/Blackout and excludes the uncommitted Band draft. |
| Use as kaleido source; delete that asset while Band save is held | Source PATCH commits; DELETE returns 400 because the asset is referenced, and the asset remains stored. |
| Select a new populated gallery set; Next picture while Band save is held | Runtime command queue executes Next against the newly committed set. Both old and new sets contain two items. |

The default behavior-contract fixture exercises the checked-out HTML through the existing real backend fixture. It does not read Git history or need the deployed release object. The earlier paired comparison against `671b64b` and review 6148413477 established the retained action paths; current tests assert those behaviors directly. The gallery probe drains the real runtime command queue and records the committed set seen by its handler.

## Layout split review fixes

[Review 6148413477](https://github.com/pepperhorn/visualz/pull/22#pullrequestreview-6148413477) found the fixed notice covering More targets and default tests depending on historical Git/browser setup.

- The notice now stays in page flow and sticks below the measured navigation/More clearance. Long messages remain readable in a scrollable panel bounded to 30% of viewport height. Keyboard scroll clearance includes the visible notice. Error text, role, display duration and delivery path are unchanged; no pointer-event bypass or hidden error.
- Four touch cases at 360×568 and 412×640 publish short/long media errors through real runtime telemetry, retain a focused Band draft, tap More closed/open and each Audio/Scenes/Assets/System target by coordinates, and verify actual hit testing and navigation while the notice stays visible. The new regression failed before the fix at Audio's center y=91.
- Removed historical HTML setup from the default suite. The three retained deployed-behavior scenarios now run once each against the checked-out UI.
- Both layout and contract fixtures share an optional Chromium launcher that skips on missing Playwright or a missing browser executable, matching the existing browser fixture pattern.
- The production diff for this review is limited to notice CSS and measured scroll insets. No live action, autosave, scene, capture or transport behavior changed.

## Verification and artifacts

```bash
.venv/bin/ruff check .
xvfb-run -a .venv/bin/pytest -q
git diff --check
# 14 layout/accessibility cases, 3 behavior contracts and 4 touch/error cases:
VISUALZ_LAYOUT_ARTIFACTS=/tmp/visualz-0017-split-layout xvfb-run -a .venv/bin/pytest tests/web/test_phone_layout.py -q
```

Scoped run: **21 passed in 32.50 s**. Covers 360/412/1280 px, short-phone keyboard and touch hit testing, selected/focus states, exact entry, palette/scene navigation, multi-client drafts and retained action behavior. Broader queue/capture tests remain outside this split.

Empty Chromium cache check:

```text
PLAYWRIGHT_BROWSERS_PATH=<new empty directory> .venv/bin/python -m pytest tests/web/test_phone_layout.py tests/web/test_browser.py -q -rs
22 skipped in 11.05s; no errors
```

Post-deslop verification on code commit `1934a84782d771067ae948ec5e8e0f42be0b6a1e`:

```text
Worktree Ruff: All checks passed!
Worktree Xvfb/Chromium full suite: 448 passed, 1 warning in 134.48s
Depth-one clone Ruff: All checks passed!
Depth-one clone Xvfb/Chromium full suite: 448 passed, 1 warning in 134.98s
Both git diff --check runs: clean
```

The warning is the existing pygame/pkg_resources deprecation. The depth-one clone is `/tmp/visualz-0017-shallow.wUY7p5`; `git rev-parse --is-shallow-repository` returned `true`, `671b64b` could not be resolved, and Python imported `visualz` from that clone. The clone reused the worktree's dependency environment with `PYTHONPATH` pointing at its own checkout. The final follow-up commit only records this evidence in this handoff.

Logs: `/tmp/visualz-0017-r4-verified.log`, `/tmp/visualz-0017-r4-shallow.log`, `/tmp/visualz-0017-r4-shallow-evidence.log`, `/tmp/visualz-0017-r4-no-browser.log`. Pre-fix touch failure: `/tmp/visualz-0017-r4-reproduce.log`. Refreshed Live/Look artifacts: `/tmp/visualz-0017-r4-layout/live-{360,412,1280}.png` and `look-{360,412,1280}.png`.

## Decisions and limitations

- Existing Scenes request/capture timing is preserved, including any broader ordering limitations of the deployed release. No claim that scene ordering is solved; it remains deferred.
- Static artwork illustrates modes; overlay thumbnails retain the real preview endpoint. No external resources.
- Chromium only. No Safari, physical handset, stage rendering performance, hardware or Pi testing.
- GBrain context read earlier in this task: `projects/visualz-fractional-sliders-pr-14`, `projects/visualz-overlay-tile-release-pr-19`, `projects/visualz-backup-backend-pr-15`, `projects/visualz-system-backup-pr-21`. Repo docs and the approved addendum govern this result.
- Orch-deslop reviewed the code and prose, aligned the notice formatting and renamed the leftover parity asset label to match the current-UI contract tests. Pre-cleanup full run: 448 passed, one existing pygame warning, in 142.99 s. Final worktree and shallow-checkout verification passed as recorded above.

## Next step

Independent review of the final pushed head on the same draft PR. No open implementation question. No merge, watch or child work performed.
