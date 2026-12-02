# 0024 — Scene Builder implementation plan

Approved scope: [scene layers spec](../specs/0024-scene-layers.md). Captions are separate feasibility work. No live deployment from intermediate tasks.

## T1 — Persistence and atomic cue contract
- Depends on: deployed baseline ac834b5, current main.
- Owns: scene and state schema/defaults/migrations, Store, scene cue API, backup reference handling, corresponding state/server/schema tests and handoffs. Do not edit renderer or UI.
- Acceptance: version and document compatibility, stable scene-owned layer IDs, back-to-front order, independent visibility, copy from library without template coupling, generator/image/solid backgrounds, complete timing settings. Missing legacy layer configuration means unchanged; explicitly empty clears. Cue atomically replaces the configured live snapshot and restarts timelines even when the same scene is recalled. Live overrides never edit the saved scene. Blackout remains independent. Validate dangling asset and library references and show-backup round-trip. Commit the precise contract for later tasks. New behavior remains unexposed until renderer and UI integration.
- Verify: Ruff, state/server/schema regressions, full Chromium/Xvfb and diff checks.

## T2 — Stage rendering, timing and composite preview
- Depends on: T1 merged contract.
- Owns: renderer, overlay compositor/layout, preview handler integration and their tests/handoffs. Do not edit editor UI.
- Acceptance: back-to-front blending and stable visibility, generator/fixed image/solid, atomic cues, cut plus six independent entry and exit presets, plain text stay-on/once/loop with hold and post-exit gap, and scrolling credits with speed/once/loop and gap. Recalling restarts; hide cancels. Deterministic preview and stage timing, standalone overlays and Blackout compatible. Bounded resource use and no fixed UI layer-count cap. Explicitly distinguish host GL tests from hardware.
- Verify: forced GLES, deterministic clock/framebuffer tests, preview tests, Ruff, full Chromium/Xvfb.

## T3 — Scenes builder and Live recall
- Depends on: T1 and T2 merged.
- Owns: web UI and browser tests/handoffs.
- Acceptance: add/edit/reorder/hide/remove layers inline in Scenes, edit copies without modifying templates, background chooser, animation controls by type, working composite preview, explicit save/update, compact Live dropdown and re-recall, clear indication of live overrides. Maintain keyboard/touch access and independent transport; overnight reconnect or stale pending writes must not replay cues or alter saved scenes. Keep existing legacy workflows.
- Verify: two-client/browser cue and draft races, phone/desktop layout, backup compatibility smoke, Ruff and full Chromium/Xvfb.

Lead independently reviews each head, merges in order, then rehearses upgrade/rollback and qualifies usable stack depth with visuals and USB capture on videopi during an approved restart window.
