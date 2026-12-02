# 0024-t2 — Scene rendering and preview

- Type: dispatch · date 2026-12-02 · base: e0d753a
- Branch: `orch/0024-t2-scene-rendering` · port 5442
- [Spec](../specs/0024-scene-layers.md) · [Plan](../plans/0024-scene-layers.md) · [T1 exact contract](2026-12-02-0024-t1-scene-cue-contract--codex-to-lead.md)

Own renderer, overlay compositor/layout, scene preview integration, matching tests and T2 handoffs only. Use one immutable Store snapshot for mode, look, live background and the layer stack. Restart timelines on cue generation, start newly visible layers and cancel repeats when hidden. Compare null legacy stack and explicit empty stack, and preserve standalone overlay cues, transport and Blackout. Stage must support generator, fixed image and solid, ordered still images and texts, layered opacity, six independent entry and exit presets plus cut, scheduled text holds and gaps, and scrolling credits. Use a shared timeline function for stage and preview, and document the preview wire contract including safe unsaved edits, elapsed time, error and caching behavior for T3. Preview must not apply a live cue or write state. Keep resource use bounded on low profile and exercise realistic mixed stacks. No editor changes, broad API refactor or Pi access.

Verify stage/preview parity by deterministic clocks and pixels, GPU lifecycle across retiming and resize, existing rendering/modes, forced GLES, full Chromium/Xvfb, Ruff, diff and orch-deslop. Open draft and return exact head, limitations and sample T3 requests. No merge, watch or child work. The lead handles independent review and release.

## Receiver ack
Acknowledged: implement ordered scene backgrounds/layers and shared deterministic timing/preview from the T1 snapshot. Preserve standalone overlays and Blackout; verify pixels, lifecycle, GLES and full suite. Only T2-owned files. No open scope questions; no Pi, merge, watch or child work.
