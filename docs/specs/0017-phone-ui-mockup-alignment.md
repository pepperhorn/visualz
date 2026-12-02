# 0017 — Align the phone UI with the Visualz mockups

- **Status:** approved
- **Ledger:** 0017 · **Plan:** [0017-phone-ui-mockup-alignment](../plans/0017-phone-ui-mockup-alignment.md)
- **Author:** lead · **Date:** 2026-12-02

## Audit

Compared the supplied Live, Look, and Lower Third mockups with the deployed control UI on videopi in a 412 × 915 phone viewport.

| Mockup intent | Observed on videopi | Change |
|---|---|---|
| Live puts show actions and status in one glance | Eight text buttons in a tall two-column card. Now Playing and the expanded auto-cycle editor come before overlay tiles. The Live page is about 3,866 CSS px high. The sticky buttons use two rows. | Give the eight modes recognizable, static art in a compact grid. Bring overlay thumbnails forward. Use a short auto-cycle summary with a separate detail disclosure. Keep slide controls and Blackout reachable in one compact live control row. |
| Audio activity visible while calling the show | Current input meter appears only on Audio. | Reuse live input telemetry on Live. Label the actual USB slots, not guessed mixer strip names. |
| Look promotes quick decisions | Style is a select and common settings are number fields. Palette editing, theme and mode parameters occupy much of the page. | Expose Pixel, Halftone, and Off directly. Bring palette swatches and common sliders forward with scene recall. Keep detailed settings available under disclosures. |
| Overlay edit starts with a visual and a short list of controls | Real preview already exists. The Lower Third dialog nests text fields deeply, Font is a plain select, and animation starts over 2,700 px down. | Keep a prominent 16:9 preview. Put Text, Font, Size, colour, position, and animation near the top, and tuck secondary controls into disclosure. Coordinate with the overlay toggle and font-picker tasks. |
| Phone navigation makes main actions discoverable | On a 412 px viewport, Assets and System are clipped off the end of the scrollable top tab row. | Keep primary tabs visible and provide an explicit More entry for secondary pages on phones. Preserve desktop navigation. |

The engineer mixer, channel detail, and personal-monitor mockups describe a separate live mixer feature (0002, with X32 follow-on 0004). Current USB input to Visualz supplies audio samples; it does not supply the network connection, control surface, or per-bus permissions those pages need. Do not add placeholder faders, channel settings, or sample mixer telemetry.

## Acceptance criteria

- [ ] A1 — On a normal portrait phone, all eight modes and the overlay tiles appear before detailed configuration. Primary controls are easy to reach on a 360 px screen too, with no page-level horizontal overflow.
- [ ] A2 — Live shows real audio activity and the current one-based USB input selections. Blackout, previous, next, and clear remain reachable outside editor forms and retain their behaviour and accessible feedback.
- [ ] A3 — Look offers one-tap style selection, palette swatches and ordinary scene switching. Keep exact numeric entry alongside sliders and retain the existing advanced settings.
- [ ] A4 — A phone can edit a lower third's content, font, position, and timing without scrolling through unrelated settings. Preserve all current fields, rejected-file reporting, and accurate previews. No writes when opening an editor.
- [ ] A5 — Every existing page is reachable on phone and desktop. Preserve button labels for assistive technology, keyboard operations, focus, ordered autosave, multi-client state and offline behavior. Use static artwork and local assets. Test saved and selected states as well as layout.

## Open questions

None for the Visualz UI. Network mixer control is a separate milestone.
