# 0023 — Five new live visual modes

- Status: approved by request · Ledger: 0023
- Known context: GBrain `projects/visualz-stage-engine-pr-12` and `projects/visualz-phone-layout-pr-22`.

Add Spectrum Grid (real FFT bands), Oscilloscope (stereo waveform with a fading trail), Star Tunnel (smooth travel with a kick-driven speed burst), Ribbons (layered waves shaped by bass, mids and highs), and Beat Mosaic (large tiles rearranged on beat events). Use the selected palette as appropriate, follow the existing look and overlays pipeline, and avoid full-screen flashing. Give each mode visible idle output and a distinct response to controlled audio. New modes must be selectable from Live and optional in Auto-cycle, not inserted into existing show sequences. Preserve saved mode settings, current mode, scene recalls, palettes and user content.

Target the Pi's existing low profile. Use bounded GLSL ES work and small reused buffers. Validate shader compilation, stage output, behaviour under silence and audio, transitions and existing modes under Xvfb. Measure performance on videopi with equivalent settings against existing modes before recommending them for Auto-cycle. Do not silently substitute synthetic metrics for hardware qualification.
