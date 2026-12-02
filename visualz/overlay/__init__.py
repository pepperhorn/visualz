"""Cached overlay elements, animated ES 2 quads, and Pillow previews."""

import json
import logging
import re
from pathlib import Path

from PIL import Image

from visualz.overlay.layout import (
    THEME,
    asset_path,
    logo_image,
    position,
    text_image,
)
from visualz.overlay.composite import Compositor
from visualz.overlay.scene import Timelines, elements
from visualz.schema import validate
from visualz.schema.profiles import profile_defaults, resolve_profile

log = logging.getLogger(__name__)


def render_preview(template, variables, size, *, data_dir="data", theme=None):
    """Return an RGBA image; optional context resolves assets and theme references."""
    theme = THEME if theme is None else theme
    variables = {**template.get("variables", {}), **variables}
    canvas = Image.new("RGBA", size)
    for block in template["texts"]:
        image = text_image(block, variables, theme, data_dir)
        canvas.alpha_composite(
            image,
            position(block["position"], image.size, size, block.get("x", 0), block.get("y", 0)),
        )
    logo = template.get("logo")
    if logo:
        try:
            path = asset_path(data_dir, logo["asset"])
            if path.suffix == ".json":
                manifest = validate("logo_loop", json.loads(path.read_text()))
                path = path.parent / manifest["frames"][0]
            image = logo_image(path, logo, cap=2048)
            image.putalpha(image.getchannel("A").point(lambda a: round(a * logo["opacity"])))
            canvas.alpha_composite(
                image, position(logo["corner"], image.size, size, margin=logo["margin"])
            )
        except (OSError, ValueError, KeyError):
            log.warning("Cannot render logo %s", logo["asset"], exc_info=True)
    return canvas


def animation(template, elapsed, leaving=False):
    """Return opacity and horizontal displacement (in output-width units)."""
    anim = template["animation"]
    style = anim["leave" if leaving else "enter"]
    duration = anim["duration"]
    progress = min(1.0, max(0.0, elapsed / duration)) if duration else 1.0
    if not leaving and style == "mtv":
        repeat = anim["repeat_minutes"] * 60
        phase = elapsed % repeat if repeat else elapsed
        return (1.0, 0.0) if phase < anim["show_seconds"] else (0.0, 0.0)
    visibility = 1 - progress if leaving else progress
    if style in ("cut", "mtv"):
        return (0.0, 0.0) if leaving else (1.0, 0.0)
    if style == "slide":
        return 1.0, (1 - visibility) * (-1 if leaving else 1)
    return visibility, 0.0


class Overlay:
    """GL methods run on the context thread. runtime enables boot URL and detection."""

    def __init__(self, context, data_dir, *, runtime=None):
        self.context, self.data_dir, self.runtime = context, Path(data_dir), runtime
        self.compositor = Compositor(context.size)
        self.timelines = Timelines()
        self.scene_elapsed = {}
        self.active = None
        self.started = None
        self.changed = 0
        self.outgoing = None
        self.frozen = None
        self.cache = {}
        self.used = set()
        self.loop_cache = {}
        self.failed = set()
        self.blackout = 1.0
        self.last = None

    def _texture(self, key, make_image):
        from visualz.gl import Texture

        self.used.add(key)
        if key not in self.cache:
            image = make_image()
            self.cache[key] = Texture(image.size, image)
            # Keep persistent element textures within 32 MiB, regardless of stack depth.
            total = sum(t.size[0] * t.size[1] * 4 for t in self.cache.values())
            for old in list(self.cache):
                if total <= 32 * 1024 * 1024:
                    break
                if old != key:
                    texture = self.cache.pop(old)
                    total -= texture.size[0] * texture.size[1] * 4
                    texture.close()
        return self.cache[key]

    def _draw(self, texture, point, opacity, shift=0, size=None):
        self.compositor.draw(texture, point, opacity, shift, size)

    def _logo(self, logo, elapsed, profile):
        path = asset_path(self.data_dir, logo["asset"])
        cap = profile_defaults(profile)
        if path.suffix == ".json":
            key = (str(path), profile)
            if key not in self.loop_cache:
                manifest = validate("logo_loop", json.loads(path.read_text()))
                frames = manifest["frames"]
                # Resample high-profile uploads when running on the low profile.
                count = min(
                    len(frames),
                    cap["logo_frames"],
                    max(1, round(manifest["duration"] * cap["logo_fps"])),
                )
                selected = [frames[i * len(frames) // count] for i in range(count)]
                self.loop_cache[key] = (manifest["duration"], selected)
            duration, frames = self.loop_cache[key]
            index = int((elapsed % duration) / duration * len(frames))
            current = None
            for offset in (0, 1):
                frame = path.parent / frames[(index + offset) % len(frames)]
                tex = self._texture(
                    ("logo", str(frame), logo["size"], cap["logo_size"]),
                    lambda: logo_image(frame, logo, cap["logo_size"]),
                )
                if offset == 0:
                    current = tex
            return current
        return self._texture(
            ("logo", str(path), logo["size"], cap["logo_size"]),
            lambda: logo_image(path, logo, cap["logo_size"]),
        )

    def _template(self, template, variables, theme, elapsed, opacity, shift, profile):
        merged = {**template.get("variables", {}), **variables}
        for block in template["texts"]:
            # Only variables referenced by this block invalidate its texture.
            values = tuple(
                (name, merged.get(name, ""))
                for name in re.findall(r"\{\{\s*(\w+)\s*\}\}", block["text"])
            )
            key = ("text", repr(dict(block)), values, tuple(theme.items()))
            texture = self._texture(key, lambda: text_image(block, merged, theme, self.data_dir))
            self._draw(
                texture,
                position(
                    block["position"],
                    texture.size,
                    self.context.size,
                    block.get("x", 0),
                    block.get("y", 0),
                ),
                opacity,
                shift,
            )
        logo = template.get("logo")
        if logo:
            try:
                texture = self._logo(logo, elapsed, profile)
                scale = logo["size"] / max(texture.size)
                display_size = tuple(max(1, round(v * scale)) for v in texture.size)
                self._draw(
                    texture,
                    position(
                        logo["corner"], display_size, self.context.size, margin=logo["margin"]
                    ),
                    opacity * logo["opacity"],
                    shift,
                    size=display_size,
                )
            except (OSError, ValueError, KeyError) as exc:
                if logo["asset"] not in self.failed:
                    log.warning("Cannot load logo %s: %s", logo["asset"], exc)
                    self.failed.add(logo["asset"])

    def _layers(self, state, now, profile):
        settings = state["settings"]
        if self.frozen:
            surface, anim, started = self.frozen
            elapsed = now - started
            if elapsed < anim["duration"]:
                opacity, shift = animation({"animation": anim}, elapsed, True)
                self.compositor.draw(surface.texture, (0, 0), opacity, shift, premultiplied=True)
            else:
                surface.close()
                self.frozen = None
        if self.outgoing:
            old, start, pose, leave_started = self.outgoing
            if now - leave_started < old["animation"]["duration"]:
                elapsed = now - leave_started
                opacity, shift = animation(old, elapsed, True)
                remaining = 1 - elapsed / old["animation"]["duration"]
                shift += pose[1] * (remaining if old["animation"]["leave"] == "slide" else 1)
                self._template(
                    old,
                    state["now_playing"],
                    settings["theme"],
                    now - start,
                    opacity * pose[0],
                    shift,
                    profile,
                )
            else:
                self.outgoing = None
        template = self.active
        if template:
            opacity, shift = animation(template, now - self.changed)
            if opacity > 0:
                self._template(
                    template,
                    state["now_playing"],
                    settings["theme"],
                    now - self.changed,
                    opacity,
                    shift,
                    profile,
                )

    def _frame(self, state, now, profile, stage):
        cue = state.get("live_scene", {})
        for texture, point, opacity, size in elements(
            cue.get("layers"),
            self.scene_elapsed,
            self.context.size,
            state["now_playing"],
            state["settings"]["theme"],
            self.data_dir,
            profile,
            self._texture,
        ):
            self._draw(texture, point, opacity, size=size)
        self._layers(state, now, profile)
        if now - self.started < 20 and stage.get("control_urls"):
            block = dict(
                text="\n".join(stage["control_urls"]),
                font="Poppins",
                size=20,
                colour="#ffffff",
                background="#000000cc",
                padding=12,
            )
            key = ("boot", block["text"])
            texture = self._texture(key, lambda: text_image(block, {}, THEME, self.data_dir))
            self._draw(texture, (20, 20), 1.0)

    def draw(self, state, now):
        if self.started is None:
            self.started = now
        first_frame = self.last is None
        dt = max(0, now - self.last) if not first_frame else 0
        self.last = now
        self.used = set()
        if self.compositor.size != self.context.size:
            self.compositor.close()
            self.compositor = Compositor(self.context.size)
            if self.frozen:
                self.frozen[0].close()
                self.frozen = None
        self.scene_elapsed = self.timelines.update(
            state.get("live_scene", {"generation": 0, "layers": None}), now
        )
        settings = state["settings"]
        black = settings["blackout"]
        target = 0.0 if black["enabled"] and black["overlay"] else 1.0
        step = dt / black["fade_seconds"] if black["fade_seconds"] and not first_frame else 1
        self.blackout += max(-step, min(step, target - self.blackout))
        stage = self.runtime.status().get("stage", {}) if self.runtime else {}
        profile = resolve_profile(settings["hardware_profile"], stage.get("hardware_profile"))
        template = state["overlays"].get(state["active_overlay"])
        identity = template["id"] if template else None
        if identity != (self.active["id"] if self.active else None):
            pose = animation(self.active, now - self.changed) if self.active else (0, 0)
            anim = self.active["animation"] if self.active else None
            if pose[0] and anim["leave"] not in ("cut", "mtv") and anim["duration"]:
                if self.outgoing or self.frozen:
                    surface = self.compositor.freeze(lambda: self._layers(state, now, profile))
                    if self.frozen:
                        self.frozen[0].close()
                    self.frozen = (surface, anim, now)
                    self.outgoing = None
                    self.used.clear()
                else:
                    self.outgoing = (self.active, self.changed, pose, now)
            # A cut affects the departing active template, not earlier leaves.
            self.active, self.changed = template, now
        else:
            self.active = template
        self.compositor.render(lambda: self._frame(state, now, profile, stage), self.blackout)
        for key in self.cache.keys() - self.used:
            texture = self.cache.pop(key)
            texture.close()
        live_paths = {
            str(asset_path(self.data_dir, t["logo"]["asset"]))
            for t in (template, self.outgoing[0] if self.outgoing else None)
            if t and t.get("logo")
        }
        self.loop_cache = {k: v for k, v in self.loop_cache.items() if k[0] in live_paths}

    def close(self):
        for texture in self.cache.values():
            texture.close()
        self.cache.clear()
        if self.frozen:
            self.frozen[0].close()
            self.frozen = None
        self.compositor.close()
