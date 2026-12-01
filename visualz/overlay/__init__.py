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


VERTEX = """attribute vec2 position; attribute vec2 texcoord;
varying vec2 uv; uniform vec2 origin; uniform vec2 extent;
void main(){uv=texcoord; gl_Position=vec4(origin+position*extent,0.,1.);}"""


class Overlay:
    """GL methods run on the context thread. runtime enables boot URL and detection."""

    def __init__(self, context, data_dir, *, runtime=None):
        from visualz.gl import Program, Quad, TEXTURED

        self.context, self.data_dir, self.runtime = context, Path(data_dir), runtime
        self.program, self.quad = Program(TEXTURED, vertex=VERTEX), Quad()
        self.active = None
        self.started = None
        self.changed = 0
        self.outgoing = None
        self.frozen = None
        self.capture = None
        self.images = {}
        self.serial = 0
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
            self.images[self.cache[key]] = image
        return self.cache[key]

    def _draw(self, texture, point, opacity, shift=0, size=None):
        width, height = self.context.size
        w, h = size or texture.size
        x, y = point
        if self.capture is not None:
            image = self.images[texture]
            if image.size != (w, h):
                image = image.resize((w, h), Image.Resampling.LANCZOS)
            else:
                image = image.copy()
            image.putalpha(image.getchannel("A").point(lambda a: round(a * opacity)))
            self.capture.alpha_composite(image, (round(x + shift * width), round(y)))
            return
        self.program.use(
            origin=(2 * (x + w / 2) / width - 1 + 2 * shift, 1 - 2 * (y + h / 2) / height),
            extent=(w / width, h / height),
        )
        self.quad.draw(self.program, texture, opacity)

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

    def _layers(self, state, now, profile, factor):
        settings = state["settings"]
        if self.frozen:
            key, anim, started = self.frozen
            elapsed = now - started
            if elapsed < anim["duration"]:
                opacity, shift = animation({"animation": anim}, elapsed, True)
                self.used.add(key)
                self._draw(self.cache[key], (0, 0), opacity * factor, shift)
            else:
                self.frozen = None
        if self.outgoing:
            old, start, pose = self.outgoing
            if now - self.changed < old["animation"]["duration"]:
                elapsed = now - self.changed
                opacity, shift = animation(old, elapsed, True)
                remaining = 1 - elapsed / old["animation"]["duration"]
                shift += pose[1] * (remaining if old["animation"]["leave"] == "slide" else 1)
                self._template(
                    old,
                    state["now_playing"],
                    settings["theme"],
                    now - start,
                    opacity * pose[0] * factor,
                    shift,
                    profile,
                )
            else:
                self.outgoing = None
        template = self.active
        if template:
            opacity, shift = animation(template, now - self.changed)
            if opacity * factor > 0:
                self._template(
                    template,
                    state["now_playing"],
                    settings["theme"],
                    now - self.changed,
                    opacity * factor,
                    shift,
                    profile,
                )

    def draw(self, state, now):
        if self.started is None:
            self.started = now
        first_frame = self.last is None
        dt = max(0, now - self.last) if not first_frame else 0
        self.last = now
        self.used = set()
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
            if self.outgoing or self.frozen:
                # Collapse an interrupted composite rather than dropping a visible layer.
                if self.active:
                    anim = self.active["animation"]
                elif self.outgoing:
                    anim = self.outgoing[0]["animation"]
                else:
                    anim = self.frozen[1]
                self.capture = Image.new("RGBA", self.context.size)
                try:
                    self._layers(state, now, profile, 1.0)
                    image = self.capture
                finally:
                    self.capture = None
                self.used.clear()
                self.serial += 1
                key = ("transition", self.serial)
                self._texture(key, lambda: image)
                self.frozen = (key, anim, now)
                self.outgoing = None
            else:
                self.outgoing = (self.active, self.changed, pose) if pose[0] else None
            self.active, self.changed = template, now
        else:
            self.active = template
        self._layers(state, now, profile, self.blackout)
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
            self._draw(texture, (20, 20), self.blackout)
        for key in self.cache.keys() - self.used:
            texture = self.cache.pop(key)
            self.images.pop(texture)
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
        self.images.clear()
        self.quad.close()
        self.program.close()
