# 0023-t1 · Five visual renderers

- Date: 2026-12-02 · dispatch · ledger 0023
- Branch: `orch/0023-t1-five-visual-renderers` · Base: `46e1523` · Port: 5431
- [Spec](../specs/0023-five-visual-modes.md) · [plan](../plans/0023-five-visual-modes.md)

Implement all five modes in the renderer only, with keys spectrum-grid, oscilloscope, star-tunnel, ribbons and beat-mosaic. Read the approved design in the spec. Use existing level, beat, spectrum and stereo waveform data, not external resources or assumptions about the mixer. Keep rendering work bounded and predictable on low quality. Stable Mosaic changes should follow actual beat events with no flicker on a sustained beat signal. Time integration in the tunnel should avoid phase jumps on transients. Palette use and feedback/trails must respect shared stage processing and transition behavior. Do not expose the catalog yet; T2 will handle compatibility and phone tiles.

Own renderer and renderer test files plus T1 handoffs. No changes to browser, audio capture, schema or persisted state. Verify distinct/nonblank output, synthetic audio response, beat behavior, transitions and preservation of existing modes with actual Xvfb GL rendering. Adjust renderer tests explicitly assuming exactly eight renderers while preserving their original assertions. Run Ruff, full Chromium/Xvfb, diff and orch-deslop. Draft PR and exact-head report with off-device performance observations if measured. No Pi, merge, watch or child work.

## Receiver ack

I will implement the five renderer keys with existing FFT/stereo features, bounded ES 2 shaders, beat-event Mosaic updates, integrated Tunnel motion and separate Oscilloscope trails. I own only visualz/render, tests/render and T1 handoffs. I will keep the settings catalog unchanged, verify actual Xvfb GL output and the full Chromium suite, then run orch-deslop and open a draft PR. No open questions. GBrain consulted: projects/visualz-stage-engine-pr-12 (hardware qualification remains separate).
