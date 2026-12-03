# Handoff: 0032 — Green Live overlay tiles (codex → lead)

- Date: 2026-12-03 · Type: return · Status: closed
- Ledger: 0032 · Branch: orch/0032-live-overlay-green
- Worktree: /home/t3box/.t3/worktrees/visualz/t3-9212f175-06f953ffc1689c29
- Base commit: 50f785f · Port: 5520 (no persistent server)
- PR: to be recorded in the lead ledger; draft title `Fill active Live overlay tiles green`

## Goal and context

Make the entire On tile green, including opaque thumbnail pixels. The [dispatch](2026-12-03-0032-live-overlay-green--lead-to-codex.md) defines this quick item; no separate spec or plan.

## Scope and files owned

Changed Live-only CSS in `web/index.html`, Chromium coverage in `tests/web/test_live_overlay_toggle.py`, and the 0032 acknowledgement/return handoffs. API, stage rendering, other previews, deployment, merge, watching and children are outside scope.

## Acceptance criteria

- [x] The existing authoritative `aria-pressed` state controls the fill; explicit On/Off text remains.
- [x] Opaque black preview pixels show green while white preview details remain visible.
- [x] White labels stay readable and a white keyboard focus ring is distinct from selection.
- [x] Off tiles stay neutral on hover/focus and after toggling off or switching overlays.
- [x] Toggle, pending and preview behavior remains unchanged.

## Verify with

```bash
.venv/bin/ruff check .
git diff --check
xvfb-run -a .venv/bin/pytest -q tests/web/test_live_overlay_toggle.py
xvfb-run -a .venv/bin/pytest -q
```

Verification results: Ruff and `git diff --check` pass. Targeted Chromium/Xvfb run: `10 passed, 1 warning in 18.97s`. Full suite under Chromium/Xvfb: `896 passed, 1 warning in 438.49s (0:07:18)`. The warning is the existing pygame `pkg_resources` deprecation.

## Known gotchas / decisions made

GBrain pages consulted: “Visualz overlay tile release deployed”, “Visualz overlay renderer merged”, “Visualz overlay integration merged”, and “Visualz five additional modes in Live and Auto-cycle”. Selection reconciliation already belongs to the existing toggle implementation.

The On button uses a dark green background and white text. Its thumbnail uses 40% opacity to composite every opaque pixel over green without adding markup or changing the image request. Only Live tiles receive this treatment. A separate 3px white outline marks keyboard focus. Chromium samples synthetic opaque black/white previews at widths 390 and 1280 and verifies return to neutral after off/switch.

## Open questions

None.

## Return

- Outcome: done.
- Commits: acknowledgement `eecf114`, implementation `ac96883`; this return follows both.
- Orch-deslop: reviewed the branch diff and return prose; no cleanup needed. Ruff, whitespace checks and all 10 targeted tests passed again.
- Out-of-scope issues / follow-ups: none found.
- For GBrain (lead to promote): thumbnail opacity over the selection background lets opaque preview pixels show the Live On state; background fill alone is hidden by opaque images.
