# Handoff: 0036 — Friendly Audio input picker (codex → lead)

- Date: 2026-12-03 · Type: return · Ledger: 0036 · Status: open
- Branch: orch/0036-audio-input-picker
- Worktree: /home/t3box/.t3/worktrees/visualz/t3-7ac003fc-4f201b2bac543597
- Base: a9ee588 (committed dispatch brief; implementation base 6f3fcc6)
- PR: https://github.com/pepperhorn/visualz/pull/47
- Implementation commit: 0c35b054d143e81b60f42bd312fde98e8da7a1f4
- Port: 5560 (no persistent server started)

## Goal and scope

Replace the Audio tab's repetitive ALSA list with friendly physical inputs and Advanced aliases. Scope and acceptance criteria are in [the dispatch brief](2026-12-03-0036-audio-input-picker--lead-to-codex.md). This quick item has no separate spec or plan.

Owned files: Audio presentation in web/index.html, targeted tests/web/test_review_regressions.py coverage, and 0036 handoffs. Backend/API, ALSA probing, Camera, Recorder, routing and deployment are out of scope and unchanged.

## Outcome

Done; ready for independent review. The basic list retains automatic selection and one representative per recognized card/device pair. Advanced inputs shows the remaining aliases and named/custom PCMs. The saved alias remains in its Advanced group when the toggle is off. Missing saved IDs remain selectable and marked unavailable. All selections use original IDs, with no alias substitution or metadata copying.

Acceptance criteria covered by real Chromium tests: videopc-like device inventory, friendly names and singular/plural channel counts, multiple built-in endpoints, unknown IDs, saved aliases/custom PCMs, missing IDs, Advanced toggling, refresh, reconnect, reload, keyboard device selection, device-only PATCH bodies, and unchanged unavailable channel indexes. Existing channel-boundary regressions pass.

## Decisions made

- Parse hw, plughw, sysdefault and front IDs in both CARD=/DEV= and positional forms. Group only their card/device pairs; prefer hw, then plughw, sysdefault and front for the basic representative. Every other reported ID remains available under Advanced. A missing DEV is treated as endpoint 0 for presentation only.
- Prefer a device's reported friendly name. For raw IDs, label XUSB as Behringer X-USB, Tiny as OBSBOT Tiny mic and PCH as Built-in audio. Unknown cards retain their card name. Multiple endpoints on the same card receive distinct one-based Input labels. XUSB never implies an X32 model.
- Keep native select/checkbox controls for touch and keyboard support. Advanced state is local UI state and survives renders, with no settings writes.
- Use event.currentTarget in the Advanced handler and the existing render/reconcile path. A first browser run caught a detached-element closure after reconciliation; this is fixed.
- Channel selectors are unchanged and read the exact selected ID's channel metadata, including for aliases with capacities different from hardware.

## Verification

```bash
.venv/bin/ruff check .
git diff --check
.venv/bin/pytest tests/web/test_review_regressions.py -k 'audio_input_picker or audio_channel_dropdowns or audio_dropdown_metadata' -q
xvfb-run -a .venv/bin/pytest -q
```

Full suite: 989 passed, 93 warnings in 465.26s (0:07:45), with no skipped tests. Warnings concern existing pygame/pkg_resources deprecation and unavailable OpenGL vsync under Xvfb. Targeted result: 17 passed, 18 deselected in 24.42s; no skipped browser tests. Ruff: All checks passed. Diff check: clean.

orch-deslop applied: removed unrelated whole-file formatter changes and reviewed the code diff and authored prose. Verification rerun after cleanup. An earlier full run without Xvfb was interrupted in favor of the final Xvfb run; only the completed final run is authoritative. Browser inventories are fixtures; no physical ALSA hardware was tested.

## Known gotchas and GBrain

Read GBrain background pages projects/visualz-audio-dropdowns-pr-26 and projects/visualz-preview-picker-pr-31. Playwright was installed explicitly in this worktree's Python 3.11 venv; it is not included in dev extras. GBrain code_callers/code_blast are unavailable to remote agents; local rg searches and code inspection were used for inputField's callers and render/reconcile behavior. No GBrain writes made.

## Open questions and next steps

No open implementation questions. Lead: review the draft PR at its exact head and record status in the ledger. No merge, deployment, watch or child agents were performed. No out-of-scope issues or additional follow-ups found.
