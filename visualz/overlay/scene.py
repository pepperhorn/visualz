"""Scene clocks and element geometry, independent of GL and wall time."""

import json
import logging
from functools import lru_cache
from PIL import Image
from visualz.schema import validate
from visualz.overlay.layout import (
    asset_path,
    logo_image,
    position,
    text_image,
    expand_text,
    load_font,
    text_layout,
)
from visualz.schema.profiles import profile_defaults


def transition(spec, progress, leaving=False):
    preset = spec["preset"]
    remaining = progress if leaving else 1 - progress
    opacity, x, y, scale = 1.0, 0.0, 0.0, 1.0
    if preset == "fade":
        opacity = 1 - remaining
    elif preset == "scale":
        scale = 1 - remaining
    elif preset.startswith("slide-"):
        x = remaining * {"slide-left": -1, "slide-right": 1}.get(preset, 0)
        y = remaining * {"slide-up": -1, "slide-down": 1}.get(preset, 0)
    return opacity, x, y, scale


def text_pose(timing, elapsed):
    """Opacity, x/y displacement in stage units, scale. None means hidden."""
    enter, leave = timing["enter"], timing["exit"]
    a = enter["seconds"] if enter["preset"] != "none" else 0
    b = leave["seconds"] if leave["preset"] != "none" else 0
    elapsed = max(0, elapsed)
    if timing["playback"] != "stay":
        end = a + timing["hold_seconds"] + b
        if timing["playback"] == "loop":
            cycle = end + timing["gap_seconds"]
            if not cycle:
                return None
            elapsed %= cycle
        if elapsed >= end:
            return None
    if elapsed < a:
        return transition(enter, elapsed / a)
    if timing["playback"] == "stay" or elapsed < a + timing["hold_seconds"]:
        return 1.0, 0.0, 0.0, 1.0
    return transition(leave, (elapsed - a - timing["hold_seconds"]) / b, True)


def credits_y(layer, elapsed, height, text_height):
    duration = (height + text_height) / layer["speed"]
    elapsed = max(0, elapsed)
    if layer["playback"] == "loop":
        elapsed %= duration + layer["gap_seconds"]
    if elapsed >= duration:
        return None
    return height - elapsed * layer["speed"]


class Timelines:
    def __init__(self):
        self.generation = None
        self.starts = {}

    def update(self, cue, now):
        if cue["generation"] != self.generation:
            self.starts.clear()
            self.generation = cue["generation"]
        visible = {layer["id"] for layer in cue["layers"] or [] if layer["visible"]}
        self.starts = {key: value for key, value in self.starts.items() if key in visible}
        for key in visible:
            self.starts.setdefault(key, now)
        return {key: max(0, now - value) for key, value in self.starts.items()}


def elements(layers, elapsed, size, variables, theme, data_dir, profile, cached):
    """Yield cached image/texture, point, opacity, display size in paint order."""
    for layer in layers or []:
        if not layer["visible"]:
            continue
        time = elapsed[layer["id"]]
        if layer["type"] == "image":
            logo = layer["image"]
            cap = profile_defaults(profile)["logo_size"]
            key = ("scene-image", logo["asset"], logo["size"], cap)
            texture = cached(key, lambda: still_image(data_dir, logo, cap))
            scale = logo["size"] / max(texture.size)
            display = tuple(max(1, round(v * scale)) for v in texture.size)
            yield (
                texture,
                position(logo["corner"], display, size, margin=logo["margin"]),
                logo["opacity"],
                display,
            )
            continue
        if layer["type"] == "credits":
            yield from credit_elements(layer, time, size, variables, theme, data_dir, cached)
            continue
        pose = text_pose(layer["timing"], time)
        if pose is None:
            continue
        opacity, dx, dy, scale = pose
        if opacity <= 0 or scale <= 0:
            continue
        merged = {**layer["variables"], **variables}
        blocks = layer["texts"]
        for block in blocks:
            # Cache content, never the clock or pose.
            key = (
                "scene-text",
                repr(block),
                expand_text(block["text"], merged),
                tuple(theme.items()),
            )
            texture = cached(key, lambda: text_image(block, merged, theme, data_dir))
            point = position(
                block["position"], texture.size, size, block.get("x", 0), block.get("y", 0)
            )
            display = tuple(max(1, round(v * scale)) for v in texture.size)
            point = tuple(
                round(p + (original - scaled) / 2 + shift * extent)
                for p, original, scaled, shift, extent in zip(
                    point, texture.size, display, (dx, dy), size
                )
            )
            yield texture, point, opacity, display


def still_image(data_dir, logo, cap):
    try:
        path = asset_path(data_dir, logo["asset"])
        if path.suffix == ".json":
            manifest = validate("logo_loop", json.loads(path.read_text()))
            path = path.parent / manifest["frames"][0]
        return logo_image(path, logo, cap)
    except (OSError, ValueError, KeyError) as exc:
        logging.warning("Cannot load scene image %s: %s", logo["asset"], exc)
        return Image.new("RGBA", (1, 1))


def credit_elements(layer, elapsed, size, variables, theme, data_dir, cached):
    block = layer["text"]
    lines = expand_text(block["text"], variables).split("\n")
    stride, heights = credit_measurements(data_dir, json.dumps(block, sort_keys=True), tuple(lines))
    extent = max(index * stride + h for index, h in enumerate(heights))
    y = credits_y(layer, elapsed, size[1], extent)
    if y is None:
        return
    # Rasterize only rows crossing the viewport, even for credits taller than a texture.
    first = max(0, int((-y - max(heights)) // stride) + 1)
    last = min(len(lines), int((size[1] - y) // stride) + 1)
    for index in range(first, last):
        if y + index * stride + heights[index] <= 0:
            continue
        row = {**block, "text": lines[index]}
        key = ("scene-credit", repr(row), tuple(theme.items()))
        texture = cached(key, lambda: text_image(row, {}, theme, data_dir))
        x, _ = position(row["position"], texture.size, size, row.get("x", 0), 0)
        yield texture, (x, round(y + index * stride)), 1.0, texture.size


@lru_cache(maxsize=128)
def credit_measurements(data_dir, block_json, lines):
    block = json.loads(block_json)
    font = load_font(block, data_dir)
    ascent, descent = font.getmetrics()
    stride = max(
        1,
        ascent
        + descent
        + round(block.get("padding", 0) * 2)
        + abs(round(block.get("shadow_y", 0))),
    )
    heights = tuple(
        text_layout({**block, "text": line}, {}, data_dir, font)[3][1] for line in lines
    )
    return stride, heights
