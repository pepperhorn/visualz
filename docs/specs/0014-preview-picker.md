# 0014 — Preview picker for styled choices

- **Status:** approved (human request 2026-12-02: "build it")
- **Ledger:** 0014 · **Plan:** ../plans/0014-preview-picker.md
- **Author:** lead · **Date:** 2026-12-02
- Context: GBrain `projects/visualz-live-palettes-pr-25`, `projects/visualz-asset-names-pr-27`, `projects/visualz-phone-layout-pr-22`.

## Problem
The control page renders every enumerated field as a native `<select>` (`web/index.html:1765-1784`). For styled choices the option text shows only a name. You can't see what a palette looks like until you pick it. The Live card shows swatches only for the current palette (`web/index.html:2152-2164`). Font names give no idea of the typeface, and images and logos are bare filenames, although the asset library already has thumbnails (`web/index.html:2400-2425`). Choosing by trial and error is slow on a phone during a show, and each try changes the live output.

## Goals
One reusable popup picker in `web/index.html` that replaces the native select for these fields and shows a visual preview of every option before you commit:

| Field (path key) | Option preview |
|---|---|
| `palette` (Live card, Look, scenes) | Row of the palette's colour swatches plus its name |
| `font` (overlay texts) | Option name in that typeface, plus a short sample (e.g. "Visualz 123") |
| `font_asset` | Same sample, in the uploaded font. "None / automatic" stays as the first option |
| `asset`, `source_asset`, logo asset | Thumbnail (still images and logos, as in the asset library) or a kind badge for clips and videos, plus the display name |
| `texts.position`, `logo.corner` | Small screen diagram marking the position |

Other selects (devices, audio channels, modes, quality and so on) stay native.

## Non-goals
- Live animated previews of visual modes or overlay animations (separate suggestion).
- Changing what gets saved or when: the picker commits the same value through the same `save` path as the select it replaces.
- New dependencies, a build step, or requests to external hosts (no Google Fonts).
- Changes to the schema, the state format or the renderer.

## User-visible behaviour
- The closed field looks like the current select row, but it also shows a compact preview of the current value: swatches, a type sample, or a thumbnail.
- Tap or click opens a popup listing every option with its preview. It's a bottom sheet on phones (≤600 px) and an anchored popover on wider screens. The current value is marked and scrolled into view.
- Choosing an option commits immediately and closes the popup. Escape, the close button, or a tap outside closes it without changing anything.
- Long lists (fonts, assets) get a filter box when there are more than 8 options.
- Unavailable current values (for example, a deleted asset still referenced) show as "(unavailable)" and can't be chosen, matching today's select.
- A state broadcast while the popup is open doesn't close it or lose the filter text. If the value changed remotely, the marked option updates.

## Constraints
- Accessibility: the trigger is a `button` with `aria-haspopup="listbox"` and `aria-expanded`. The popup is a `role="listbox"` with `role="option"` and `aria-selected`. Arrow keys, Home/End, Enter/Space and Escape all work, and focus returns to the trigger on close. Touch targets are at least 44 px.
- Fonts: bundled fonts in `visualz/fonts/` are not served to the browser yet. Add a read-only GET route that serves only those bundled font files, and map each `font` choice to its file. Uploaded font assets are already served under `/assets/`. Load fonts with `FontFace` and only when the popup or a trigger needs them, so the page doesn't download 17 fonts on load. Fall back to the system font while a font loads or if it fails.
- Must work alongside the in-place control reconciliation (`web/index.html:1337`) and the draft and focus protection (`web/index.html:2096`).
- Performance: opening the picker on a Pi-served page over Wi-Fi on a mid-range phone feels instant. Thumbnails use `loading="lazy"`.

## Acceptance criteria
- [ ] AC1: Palette, font, font_asset, image/logo/clip asset and position/corner fields use the picker everywhere they appear (Live, Look, Scenes, Overlays). Every other select is unchanged.
- [ ] AC2: Each option shows the preview in the Goals table. Font samples render in the real typeface (checked with `document.fonts.check` or computed style in a browser test), for bundled and uploaded fonts.
- [ ] AC3: Choosing an option saves the same value the native select would have saved, and the choice persists after a reload. Cancelling saves nothing.
- [ ] AC4: Keyboard-only and screen-reader semantics as in Constraints, covered by browser tests.
- [ ] AC5: At 360 px and 412 px widths the picker opens as a bottom sheet without horizontal scroll. On desktop it opens as a popover that stays in the viewport.
- [ ] AC6: A remote state broadcast while the picker is open keeps it open and updates the selected mark.
- [ ] AC7: The font route serves only files under `visualz/fonts/` (path traversal is rejected with 404) and nothing loads from an external host.
- [ ] AC8: Ruff and the full Chromium/Xvfb test suite pass.

## Open questions
None.
