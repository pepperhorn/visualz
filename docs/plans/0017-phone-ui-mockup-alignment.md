# Plan 0017 — Align the phone UI with the Visualz mockups

- **Spec:** [0017-phone-ui-mockup-alignment](../specs/0017-phone-ui-mockup-alignment.md)
- **Base:** main after 0012 and 0013.
- **Verification:** `.venv/bin/ruff check . && xvfb-run -a .venv/bin/pytest` with Chromium installed.

### T1 — Phone navigation, Live and Look

- **Depends on:** 0012 (sliders) and 0013 (overlay toggle).
- **Route:** implement (default).
- **Owns:** `web/index.html`, `tests/web/test_phone_layout.py`, task handoffs.
- **Acceptance:** A1–A3 and A5 for the changed pages. Test 360 px portrait, a 412 px Android viewport, and desktop. Layout ordering and hit areas must be checked in Chromium, not inferred from HTML.
- **Verify:** full suite plus representative Live and Look screenshots for review.

### T2 — Overlay editor layout

- **Depends on:** T1 and 0014 (font picker). Let 0014 land ahead of this stage.
- **Route:** implement (default).
- **Owns:** `web/index.html`, `tests/web/test_overlay_phone_layout.py`, task handoffs.
- **Acceptance:** A4 and A5 for the editor. Keep real preview, all fields and shortcuts.
- **Verify:** full suite plus Chromium layout checks for a phone-size overlay editor.

## Merge order

T1 → T2. UI-only deployment after review. No live mixer control or recorder work in this item.
