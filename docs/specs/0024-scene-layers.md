# 0024 — Scene builder and overlay layers

Status: approved.

Scene recall loads an act's saved background, colour/look and ordered overlay stack. Background choices are generator, fixed image and solid colour. Preserve existing scene behavior until explicitly configured. Each layer has independent visibility; an explicitly empty stack clears overlays. Blackout remains independent. Live gets a scene dropdown and a Recall action. Live edits change the running scene, never the saved preset; explicit Save or Update in Scenes persists changes.

Scenes has an ordered layer editor to add, reorder, toggle, edit and remove layers, with a composite preview. Overlays stays as a reusable template library. Editing a layer in Scenes edits that scene's instance, not the original template or other scenes. Allow multiple layers without a small fixed UI cap; qualify practical stack depth on videopi. First types: text/lower-third, still image/logo and scrolling credits. Credits accept multiline text, speed, once/loop and optional loop gap; restart on cue and disappear after a one-shot completes. Preserve existing standalone overlays and show backup/restore compatibility.

## Text animation and repeat

Static text layers, including lower thirds, choose an entrance and exit independently. Offer six presets for each: Fade, Slide left, Slide right, Slide up, Slide down and Scale. None is also available for an instant cut. Entrance directions describe where the text arrives from, and exit directions describe where it leaves toward. Keep the controls in the scene's layer editor and show the result in preview.

Text can stay on until hidden, play once for a chosen hold time, or repeat. Each repeat plays entrance → hold → exit → delay, with the layer hidden during the delay. Delay is adjustable and measured after the exit finishes. Recall restarts the cycle. Turning a layer off cancels future repeats. Preview and stage use the same timing. Legacy overlays keep their existing behavior. Scrolling credits keep their own speed, play-once/loop and gap controls without these entrance or exit presets.

Captions are a separate feasibility task, not a dependency. Trial a dedicated X32 USB send for one speech mic. Do not open another exclusive capture device or put recognition in the render loop. Output timed, expiring text. Benchmark latency, audience intelligibility, stage frame time and audio dropouts with realistic speech and music spill. Use a more capable local host if co-running recognition compromises the Pi. No cloud audio by default.
