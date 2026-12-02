# Handoff: 0012 — Sliders for fractional controls (lead → Codex)

- **Date:** 2026-12-02
- **Type:** quick
- **Ledger:** 0012
- **Branch:** orch/0012-fractional-control-sliders
- **Base commit:** 4df6db9
- **Port:** 5320
- **Status:** closed

## Goal

Make Gain and other fractional controls easier to adjust on a phone. Audit both the main settings views and collection editors, including any controls outside the shared form builder.

## Scope

- **Files you own:** web/index.html, tests/web/**, own handoffs.
- **Out:** schema, API, saved values, audio processing, channel selectors and mixer routing.

## Acceptance criteria

- [ ] Use accessible sliders with visible current values for bounded fractional fields. Preserve exact entry for unbounded values and where otherwise losing valid precision or range.
- [ ] Gain shows its linear multiplier and unity at 1×. Make the adjustment around unity usable despite the 0–32 range. Preserve units and sensible steps for other controls.
- [ ] Keyboard and touchscreen changes save numerical values, not strings, without a request for every drag event. Remote updates and reload keep displayed values in sync and do not interrupt active editing.
- [ ] Preserve channel numbering, integer inputs, nullable controls and existing validation. Add real Chromium regressions and summarize which fields changed or stayed numeric and why.

## Verify with

```bash
.venv/bin/ruff check .
xvfb-run -a .venv/bin/pytest
```

Run Chromium with Playwright available.

## Receiver ack

Implement bounded fractional sliders across shared forms and collection editors, with visible values, usable linear Gain adjustment around 1×, numerical commit events and editing-safe synchronization. Preserve exact entry, integer/channel/null handling and validation. Own web/index.html, tests/web/** and task handoffs only. Verify with Ruff and Chromium under Xvfb; no deployment or Pi access. No open questions.
