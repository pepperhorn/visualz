# Handoff: 0022 — Compact Look (codex → lead)

- **Date:** 2026-12-02
- **Type:** return · **Ledger:** 0022 (quick; no spec or plan)
- **Branch:** `orch/0022-compact-look`
- **Worktree:** `/home/t3box/.t3/worktrees/visualz/t3-d4965d02-e6fe7e64a7a64b85`
- **PR:** https://github.com/pepperhorn/visualz/pull/28 (draft)
- **Base:** `26bbe6d` (includes 0019 Live palette and merged 0021 Assets)
- **Implementation head:** `2398f4163c86faa0ba6ce439e71876d8ca422d3b`
- **Port:** 5420, unused; tests start isolated ephemeral servers.
- **Status:** done; ready for independent review. Final PR head is reported in the PR body and agent return; the return-document commit changes no tested code.

## Goal and context

Flatten Look for phones while retaining all controls, exact entry, saves and transport behavior. Approved [dispatch brief](2026-12-02-0022-compact-look--lead-to-codex.md). This work follows the merged compact Auto-cycle layout and Live palette move.

## Scope and owned files

- Look presentation and focus visibility in `web/index.html`.
- Focused phone coverage in `tests/web/test_phone_layout.py`; existing Look tests in `tests/web/test_browser.py` and `tests/web/test_review_regressions.py` now open the appropriate disclosure before editing.
- Task 0022 dispatch acknowledgement and this return document.
- No server, schema, save/sync handler, cue order, shared reconciliation, dependency, Pi or deployment changes. Palette selection remains on Live. No merge, watch or child work.

## Outcome and acceptance criteria

- Pixel, Halftone and Off remain prominent native buttons. Scenes is an inline, 44px-high shortcut.
- Everyday Look controls use a single flow. Fractional controls show label, slider and exact value on one row with no duplicate output line. Existing field creation and save handlers remain in use.
- Contrast/halftone, theme colours, custom palettes and mode/source settings have separate named native disclosures, initially closed. Every previous field remains reachable.
- Phone controls retain 44px hit areas; the checkbox retains its full-height clickable label. Native Tab order and focused input identity remain intact.
- Verified Chromium at 360×915, 412×915, 1280×915, 360×568 and 412×640. No horizontal overflow. Tests exercise precise entry, slider keyboard saves, Dither, advanced Contrast saves, scene recall, palette creation, remote sync and keyboard access throughout every disclosure.

## Decisions made

- Reused the existing disclosure state map with Look-specific closed defaults. Auto-cycle's default remains unchanged.
- Added a Look-only `focusin` listener that scrolls the focused element into view on the next animation frame. Native textarea focus can reveal its caret while the fixed footer still covers its centre; the added regression reproduced this at phone widths. The listener never changes focus, drafts or saves and ignores a target that has since lost focus.
- Keyboard regressions wait one animation frame after navigation so they measure the completed focus scroll and disclosure toggle.

## Verify with

```bash
.venv/bin/ruff check .
VISUALZ_LAYOUT_ARTIFACTS=/tmp/visualz-0022-final xvfb-run -a .venv/bin/pytest
git diff --check
git diff --check main...HEAD
git diff --stat main...HEAD
```

## Known gotchas and memory

GBrain search used page names `projects/visualz-phone-layout-pr-22` and `projects/visualz-compact-autocycle-pr-23` for prior layout context. Repository docs remained the scope authority. No GBrain writes.

## Open questions and follow-ups

None blocking. Lead should arrange independent exact-head review before merging. Phone verification uses Chromium viewports and touch contexts; no physical phone, Safari or Pi qualification was performed.

## Verification and cleanup

- Focused compact Look regression: 5 passed across all declared viewports.
- Existing browser and save/sync regression suite: 32 passed.
- Full suite before cleanup: `532 passed, 1 warning in 264.33s (0:04:24)`; no skips.
- Orch-deslop reviewed the full branch diff and prose. No redundant comments, wrappers, defensive branches or additional cleanup were needed.
- Final screenshots were inspected at 360 and 412px. Optional artifacts are under `/tmp/visualz-0022-final/`; they are local verification output, not repository changes.
- Final required rerun after orch-deslop:
  ```text
  Ruff: All checks passed!
  git diff --check: clean
  git diff --check main...HEAD: clean
  xvfb-run -a .venv/bin/pytest: 532 passed, 1 warning in 261.66s (0:04:21)
  ```
  No skips. Warning is the existing pygame/pkg_resources deprecation.

## Lead follow-up · exact value width

Addresses review 6151007423. The common fractional rows reserve more space for exact values and remove unused native spinner chrome from these inputs. The controls remain numeric and keep their save handlers and keyboard ordering. The layout regression measures the saved, unfocused `1.23456789` against the rendered field width at all five viewports and still checks the slider hit area.

Orch-deslop pass found no redundant code or prose. Ruff and diff checks were clean. Five focused Chromium cases and all 532 Chromium/Xvfb tests passed with one existing pygame warning. No Pi changes.

## Lead follow-up · full saved decimal precision

Addresses review 6151192364. Give exact entries a wider column and compact monospace digits, with the same numeric input, save path and minimum slider target. After save and reopening Look, the regression measures both reported values and a 24-character decimal with a four-pixel allowance. All five focused cases passed. Ruff, diff and full Chromium/Xvfb verification passed (532 tests, one existing warning). Orch-deslop found no additional changes. No Pi work.

## Lead follow-up · focused slider label clearance

Addresses review 6151387413. Compact fractional labels use smaller type so the existing focus outline clears their rendered text. The five viewport regressions now compare the label glyph bounds with the focused slider outline and retain the long-decimal and 44px target checks. Ruff and diff checks passed, all 532 Chromium/Xvfb tests passed with the existing warning, and orch-deslop found no extra cleanup. No Pi work.

## Lead follow-up · narrow content width

Addresses review 6151590651. When the panel is 332px or narrower, move the label above the row and keep slider and exact value together. This accommodates a 360px window with a classic scrollbar without squeezing either control. The new 345px viewport case models the reduced content width and checks full decimal fit, visible focus and 44px targets. Wider rows remain inline. Six focused cases, Ruff, diff and all 533 Chromium/Xvfb tests passed. No other behavior changed in the cleanup pass. No Pi changes.
