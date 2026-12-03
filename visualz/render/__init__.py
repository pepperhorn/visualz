"""Main-thread ES 2 stage with low-resolution modes and a shared look pass."""

import ctypes
import random
from pathlib import Path
import numpy as np
from visualz.gl import Program, Quad, Framebuffer, Texture, api
from visualz.schema.profiles import profile_defaults, resolve_profile
from visualz.render.shaders import BODIES, fragment, POST
from visualz.render.control import Cycle, successor
from visualz.render.motion import Motion
from visualz.render.mirror import attach as attach_mirror
from visualz.render.sources import Sources, ClipClock
from visualz.overlay.layout import colour as rgba


# Kept for the scaffold's GL lifecycle probe.
PATTERN = """precision mediump float;varying vec2 uv;uniform float time;
void main(){gl_FragColor=vec4(.5+.5*cos(time+uv.xyx*6.+vec3(0.,2.,4.)),1.);}"""


def colour(value, theme):
    value = theme[value[1:]] if value.startswith("@") else value
    return tuple(int(value[i : i + 2], 16) / 255 for i in (1, 3, 5))


def detect_profile(renderer):
    return (
        "high"
        if any(name in renderer.lower() for name in ("intel", "radeon", "nvidia", "iris"))
        else "low"
    )


class Engine:
    def __init__(self, context, store, audio, camera):
        self.context, self.store, self.audio, self.camera = context, store, audio, camera
        gl = api()
        renderer = ctypes.cast(gl.glGetString(gl.GL_RENDERER), ctypes.c_char_p).value or b""
        self.detected = detect_profile(renderer.decode())
        try:
            self.pi2 = "Raspberry Pi 2" in Path("/proc/device-tree/model").read_text()
        except OSError:
            self.pi2 = False
        self.programs = {name: Program(fragment(name)) for name in BODIES}
        self.post = Program(POST)
        self.quad, self.flipped = Quad(), Quad(flip_v=True)
        self.copy = Program("""precision mediump float;varying vec2 uv;
            uniform sampler2D image;void main(){gl_FragColor=texture2D(image,uv);}""")
        self.points = Program(
            """precision mediump float;uniform vec3 tint;
            void main(){vec2 p=gl_PointCoord-.5;float a=1.-smoothstep(.1,.5,length(p));
            gl_FragColor=vec4(tint*a,a);}""",
            vertex="""attribute vec2 position;
            uniform float point_size;void main(){gl_Position=vec4(position,0.,1.);
            gl_PointSize=point_size;}""",
        )
        self.point_buffer = gl.glGenBuffers(1)
        self.targets, self.history, self.gallery_history, self.scope_history = [], [], [], []
        self.motion = Motion()
        self.frame_dt = 0.0
        self.size = None
        self.palette = Texture((256, 1))
        self.palette_key = None
        self.waveform = Texture((256, 2))
        self.spectrum = Texture((64, 1))
        self.spectrum_data = np.full((1, 64, 4), 255, dtype=np.uint8)
        self.blank = Texture((1, 1), b"\0\0\0\xff")
        self.media = Sources(store, camera)
        self.textures = {}
        self.source_key = None
        self.cycle, self.gallery_cycle = Cycle(), Cycle()
        self.mode = self.old_mode = None
        self.changed = self.last = None
        self.clock = 0.0
        self.gallery_key = None
        self.gallery_waiting = False
        self.gallery_has_frame = False
        self.gallery_index, self.gallery_old = 0, None
        self.gallery_changed = 0.0
        self.transition = 0
        self.manual = 0
        self.recovery = None
        self.blackout = 0.0
        self.clip_clock = ClipClock()
        self.clip_positions = {}
        self.beat_sequence = 0
        self.rng = random.Random()
        store.runtime.register_command("gallery", "next", self.next)
        store.runtime.register_command("gallery", "prev", self.prev)
        store.runtime.publish_status("stage", {"hardware_profile": self.detected})
        self.mirror = attach_mirror(context, store.runtime, self.detected)

    def next(self):
        self.manual = 1

    def prev(self):
        self.manual = -1

    def _resize(self, settings):
        profile = resolve_profile(settings["hardware_profile"], self.detected)
        defaults = profile_defaults(
            profile, output=self.context.size, pi_model="pi2" if self.pi2 else None
        )
        size = tuple(
            default if settings["stage"][key] == "auto" else settings["stage"][key]
            for key, default in zip(("render_width", "render_height"), defaults["internal"])
        )
        if size != self.size:
            for target in self.targets + self.history + self.gallery_history + self.scope_history:
                target.close()
            self.targets = [Framebuffer(size) for _ in range(2)]
            self.history = [Framebuffer(size) for _ in range(2)]
            self.gallery_history = [Framebuffer(size) for _ in range(2)]
            self.scope_history = []
            for target in self.targets + self.history + self.gallery_history:
                target.bind()
                api().glClearColor(0, 0, 0, 1)
                api().glClear(api().GL_COLOR_BUFFER_BIT)
            self.size = size
            self.gallery_has_frame = False
        self.store.runtime.publish_status(
            "stage",
            dict(
                hardware_profile=profile, render_resolution=size, target_fps=defaults["target_fps"]
            ),
        )

    def _source_items(self, state, media_mode):
        settings = state["settings"]
        ps = state["picture_sets"].get(settings["picture_set"])
        items = list(ps["items"]) if ps else []
        if ps:
            items += [
                dict(asset=key, type="camera", image=image)
                for key, image in self.camera.photos(ps["id"])
            ]
        if media_mode == "kaleido" and settings["source_asset"]:
            path = settings["source_asset"]
            items = [dict(asset=path, type="clip" if path.endswith(".mp4") else "picture")]
        return ps, items

    def _gallery(self, state, audio, now, media_mode="gallery"):
        settings = state["settings"]
        background = state.get("live_scene", {}).get("background") or {}
        if background.get("type") == "image":
            self.gallery_key = None
            self.gallery_waiting = self.gallery_has_frame = False
            self.clip_clock.reset()
            item = dict(asset=background["asset"], type="picture")
            self.clip_positions = {}
            self._source_variant("fill", fixed=True)
            self.media.request([item], self.size, "fill", {})
            keep = item["asset"]
            for key in list(self.textures):
                if key != keep:
                    self.textures.pop(key)[1].close()
            ready = self.media.ready_for([item], self.size, "fill").get(keep)
            if ready and (keep not in self.textures or self.textures[keep][0] != ready[0]):
                if keep in self.textures:
                    self.textures.pop(keep)[1].close()
                self.textures[keep] = (ready[0], Texture(ready[1].size, ready[1]))
            texture = self.textures.get(keep, (0, self.blank))[1]
            return texture, texture, 1.0, 0.0, texture is not self.blank
        if media_mode is None or background.get("type") == "solid":
            self._release_sources()
            return self.blank, self.blank, 1.0, 0.0, False
        ps, items = self._source_items(state, media_mode)
        if self._source_variant(ps["fit"] if ps else "fill"):
            self.gallery_waiting = True
            self.gallery_changed = now
            self.recovery = None
        keys = tuple(i["asset"] for i in items)
        if not items:
            self._release_sources()
            return self.blank, self.blank, 1.0, 0.0, False
        gallery_key = (
            settings["picture_set"],
            settings["source_asset"] if media_mode == "kaleido" else None,
        )
        if gallery_key != self.gallery_key:
            self.gallery_key = gallery_key
            self.gallery_waiting = True
            self.gallery_index, self.gallery_old = 0, None
            self.gallery_changed = now
            self.recovery = None
            self.clip_clock.reset()
        self.gallery_index %= len(items)
        pending, self.recovery = self.recovery, None
        recover = False
        if pending and ps and ps["trigger"] != "manual":
            key, failed_slot, generation, trigger_name = pending
            requested = [items[self.gallery_index], items[(self.gallery_index + 1) % len(items)]]
            recover = (
                key == gallery_key
                and failed_slot == self.gallery_index
                and trigger_name == ps["trigger"]
                and self.media.request_failed(generation, requested, self.size, ps["fit"])
            )
        trigger = (
            ps
            and not self.gallery_waiting
            and ps["trigger"] != "manual"
            and self.gallery_cycle.tick(ps, now, audio["beat"], audio.get("beat_sequence"))
        )
        if self.manual or trigger or recover:
            self.gallery_old = keys[self.gallery_index]
            if ps and ps["order"] == "shuffle" and trigger:
                self.gallery_index = successor(list(range(len(items))), self.gallery_index, True)
            else:
                self.gallery_index = (self.gallery_index + (self.manual or 1)) % len(items)
            self.gallery_waiting = True
            self.gallery_changed = now
            self.clip_clock.reset()
            name = ps["transition"] if ps else "random"
            names = [
                "flow-warp",
                "pixel-sort",
                "kaleidoscope",
                "luminance-dissolve",
                "feedback-bloom",
            ]
            self.transition = self.rng.randrange(5) if name == "random" else names.index(name)
            self.manual = 0
        current = items[self.gallery_index]
        upcoming = items[(self.gallery_index + 1) % len(items)]
        self.clip_positions = {}
        if current["type"] == "clip":
            duration = self.media.durations.get(current["asset"], 60.0)
            speed = 0.5 + audio["level"] if current.get("audio_speed") else 1.0
            playback = current.get("playback", "loop")
            clock_key = (gallery_key, self.gallery_index, current["asset"], playback)
            self.clip_positions[current["asset"]] = self.clip_clock.position(
                clock_key,
                now,
                duration,
                playback,
                speed,
                audio["beat"],
                self.rng,
                waiting=self.gallery_waiting,
            )
        else:
            self.clip_clock.reset()
        if upcoming["type"] == "clip" and upcoming["asset"] != current["asset"]:
            self.clip_positions[upcoming["asset"]] = 0.0
        fit = ps["fit"] if ps else "fill"
        generation = self.media.request(
            [current, upcoming], self.size, fit, self.clip_positions.copy()
        )
        keep = {current["asset"], upcoming["asset"]}
        for key in list(self.textures):
            if key not in keep:
                self.textures.pop(key)[1].close()
        for key, (stamp, image) in self.media.ready_for(
            [current, upcoming], self.size, fit
        ).items():
            if key not in keep:
                continue
            previous = self.textures.get(key)
            if previous is None:
                self.textures[key] = (stamp, Texture(image.size, image))
            elif previous[0] != stamp:
                texture = previous[1]
                if texture.size == image.size:
                    texture.update(image)
                else:
                    texture.close()
                    texture = Texture(image.size, image)
                self.textures[key] = (stamp, texture)
        texture = self.textures.get(current["asset"], (0, self.blank))[1]
        old = self.textures.get(self.gallery_old, (0, texture))[1]
        if self.gallery_waiting and texture is not self.blank:
            self.gallery_waiting = False
            self.gallery_changed = now
            self.gallery_cycle = Cycle()
            if ps:
                self.gallery_cycle.tick(ps, now, audio["beat"], audio.get("beat_sequence"))
        failed_generation, failures = self.media.failed
        if (
            self.gallery_waiting
            and ps
            and ps["trigger"] != "manual"
            and failed_generation == generation
            and current["asset"] in failures
        ):
            self.recovery = (gallery_key, self.gallery_index, generation, ps["trigger"])
        progress = (
            0.0
            if self.gallery_waiting
            else min(1.0, (now - self.gallery_changed) / max(0.001, settings["fade_seconds"]))
        )
        if not self.gallery_waiting and settings["fade_seconds"] == 0:
            progress = 1.0
        return texture, old, progress, ps["amount"] if ps else 0.5, texture is not self.blank

    def _source_variant(self, fit, *, fixed=False):
        key = (self.size, fit, fixed)
        if key != self.source_key:
            for _, texture in self.textures.values():
                texture.close()
            self.textures.clear()
            self.source_key = key
            return True
        return False

    def _release_sources(self):
        self.media.request([], self.size, "fill", {})
        for _, texture in self.textures.values():
            texture.close()
        self.textures.clear()
        self.clip_positions.clear()
        self.clip_clock.reset()
        self.recovery = None
        self.gallery_key = None
        self.gallery_waiting = self.gallery_has_frame = False
        self.manual = 0

    def _draw_mode(self, name, target, state, audio, source, old, progress, amount, present):
        gl = api()
        if name == "oscilloscope" and not self.scope_history:
            self.scope_history = [Framebuffer(self.size)]
            self.scope_history[0].texture.bind()
            gl.glTexParameteri(gl.GL_TEXTURE_2D, gl.GL_TEXTURE_MIN_FILTER, gl.GL_NEAREST)
            gl.glTexParameteri(gl.GL_TEXTURE_2D, gl.GL_TEXTURE_MAG_FILTER, gl.GL_NEAREST)
            self.scope_history[0].bind()
            gl.glClearColor(0, 0, 0, 1)
            gl.glClear(gl.GL_COLOR_BUFFER_BIT)
        target.bind()
        gl.glDisable(gl.GL_BLEND)
        if (
            name == "gallery"
            and self.gallery_waiting
            and self.gallery_has_frame
            and (state.get("live_scene", {}).get("background") or {}).get("type", "generator")
            == "generator"
        ):
            self.copy.use()
            self.gallery_history[0].texture.bind()
            gl.glUniform1i(gl.glGetUniformLocation(self.copy.id, "image"), 0)
            self.flipped.draw(self.copy)
            return
        background = state.get("live_scene", {}).get("background") or {}
        if background.get("type") == "solid":
            c = rgba(background["colour"], state["settings"]["theme"])
            gl.glClearColor(*(v / 255 for v in c[:3]), 1)
            gl.glClear(gl.GL_COLOR_BUFFER_BIT)
            return
        if background.get("type") == "image":
            self.copy.use()
            source.bind()
            gl.glUniform1i(gl.glGetUniformLocation(self.copy.id, "image"), 0)
            self.quad.draw(self.copy)
            return
        program = self.programs.get(name, self.programs["plasma"])
        look = state["settings"]["look"]
        values = {
            key: float(audio[key]) * look["reactivity"]
            for key in ("bass", "mid", "treble", "level", "beat")
        }
        quality = state["settings"]["modes"].get(name, {}).get("quality", "auto")
        params = state["settings"]["modes"].get(name, {}).get("params", {})

        def parameter(key, default, lo, hi):
            value = params.get(key, default)
            return max(lo, min(hi, value)) if isinstance(value, (int, float)) else default

        program.use(
            time=(self.clock * parameter("speed", 1.0, 0.0, 5.0)) % 10000,
            travel=self.motion.travel,
            layout=float(self.motion.layout),
            reactivity=look["reactivity"],
            trail_decay=float(np.exp(-self.frame_dt * 5)),
            trail_step=1 / 255 if self.frame_dt > 0 else 0.0,
            zoom=parameter("zoom", 1.0, 0.25, 4.0),
            intensity=parameter("intensity", 1.0, 0.0, 2.0),
            resolution=self.size,
            **values,
            amount=amount,
            progress=progress,
            transition=self.transition,
            has_source=float(present),
            quality={"low": 0.0, "medium": 0.5, "high": 1.0}.get(
                quality,
                1.0
                if resolve_profile(state["settings"]["hardware_profile"], self.detected) == "high"
                else 0.0,
            ),
        )
        for unit, (uniform, texture) in enumerate(
            (
                ("source", source),
                ("previous", old),
                ("waveform", self.waveform),
                ("spectrum", self.spectrum),
            )
        ):
            if name in ("chromascope", "gallery") and uniform == "previous":
                texture = (self.history if name == "chromascope" else self.gallery_history)[
                    0
                ].texture
            if name == "oscilloscope" and uniform == "previous":
                texture = self.scope_history[0].texture
            texture.bind(unit)
            gl.glUniform1i(gl.glGetUniformLocation(program.id, uniform), unit)
        self.quad.draw(program)
        if name == "chromascope":
            points = (
                np.column_stack((audio["waveform_left"], audio["waveform_right"])).astype("float32")
                * 0.85
            )
            # Idle orbit keeps this mode alive with a missing or silent device.
            if audio["level"] < 0.001:
                phase = np.linspace(0, 6.283, 256)
                points = (
                    np.column_stack(
                        (np.sin(phase + self.clock * 0.2), np.sin(phase * 2 + self.clock * 0.17))
                    ).astype("float32")
                    * 0.35
                )
            self.points.use(
                tint=colour(state["settings"]["theme"]["accent"], {}),
                point_size=3.0 + audio["bass"] * 4,
            )
            gl.glBindBuffer(gl.GL_ARRAY_BUFFER, self.point_buffer)
            gl.glBufferData(gl.GL_ARRAY_BUFFER, points.nbytes, points, gl.GL_DYNAMIC_DRAW)
            location = gl.glGetAttribLocation(self.points.id, "position")
            gl.glEnableVertexAttribArray(location)
            gl.glVertexAttribPointer(location, 2, gl.GL_FLOAT, False, 0, ctypes.c_void_p(0))
            gl.glEnable(gl.GL_BLEND)
            gl.glBlendFunc(gl.GL_ONE, gl.GL_ONE_MINUS_SRC_ALPHA)
            gl.glDrawArrays(gl.GL_POINTS, 0, len(points))
            gl.glDisableVertexAttribArray(location)
            gl.glDisable(gl.GL_BLEND)
        if name in ("chromascope", "gallery", "oscilloscope"):
            history = {
                "chromascope": self.history,
                "gallery": self.gallery_history,
                "oscilloscope": self.scope_history,
            }[name]
            history[0 if name == "oscilloscope" else 1].bind()
            self.copy.use()
            target.texture.bind()
            gl.glUniform1i(gl.glGetUniformLocation(self.copy.id, "image"), 0)
            self.flipped.draw(self.copy)
            history.reverse()
            if name == "gallery" and present:
                self.gallery_has_frame = True

    def draw(self, state, audio_frame, now):
        settings, audio = state["settings"], dict(audio_frame)
        sequence = audio.get("beat_sequence")
        if sequence is not None:
            audio["beat"] = sequence > self.beat_sequence
            self.beat_sequence = sequence
        self._resize(settings)
        dt = 0 if self.last is None else min(1.0, max(0.0, now - self.last))
        self.last = now
        self.frame_dt = dt
        tunnel_speed = settings["modes"].get("star-tunnel", {}).get("params", {}).get("speed", 1.0)
        tunnel_speed = (
            max(0.0, min(5.0, tunnel_speed)) if isinstance(tunnel_speed, (int, float)) else 1.0
        )
        self.motion.tick(
            dt,
            audio_frame,
            settings["look"]["speed"] * tunnel_speed,
            settings["look"]["reactivity"],
        )
        self.clock += dt * settings["look"]["speed"]
        if self.cycle.tick(settings["auto_cycle"], now, audio["beat"], sequence):
            mode = successor(
                list(settings["auto_cycle"]["modes"]),
                settings["mode"],
                settings["auto_cycle"]["shuffle"],
            )
            self.store.submit({"settings": {"mode": mode}})
        mode = settings["mode"]
        if mode != self.mode:
            if mode == "oscilloscope":
                for target in self.scope_history:
                    target.bind()
                    api().glClearColor(0, 0, 0, 1)
                    api().glClear(api().GL_COLOR_BUFFER_BIT)
            self.old_mode, self.mode = self.mode, mode
            self.changed = now
        fade = min(1.0, (now - self.changed) / max(0.001, settings["fade_seconds"]))
        if settings["fade_seconds"] == 0:
            fade = 1.0
        media_mode = None
        if mode in ("gallery", "kaleido"):
            media_mode = mode
        elif fade < 1 and self.old_mode in ("gallery", "kaleido"):
            media_mode = self.old_mode
        source, old, progress, amount, present = self._gallery(state, audio, now, media_mode)
        wave = np.zeros((2, 256, 4), dtype=np.uint8)
        for index, key in enumerate(("waveform_left", "waveform_right")):
            wave[index, :, :3] = ((np.asarray(audio[key]) + 1) * 127.5).astype("uint8")[:, None]
        wave[:, :, 3] = 255
        self.waveform.update(wave.tobytes())
        if mode == "spectrum-grid" or (fade < 1 and self.old_mode == "spectrum-grid"):
            self.spectrum_data[0, :, :3] = (
                np.clip(np.asarray(audio["spectrum"]) * settings["look"]["reactivity"], 0, 1) * 255
            ).astype(np.uint8)[:, None]
            self.spectrum.update(self.spectrum_data.tobytes())
        self._draw_mode(mode, self.targets[0], state, audio, source, old, progress, amount, present)
        if self.old_mode and fade < 1:
            self._draw_mode(
                self.old_mode, self.targets[1], state, audio, source, old, progress, amount, present
            )
        else:
            fade = 1.0
        look, gl = settings["look"], api()
        palette = settings["palettes"][look["palette"]]
        if tuple(palette) != self.palette_key:
            stops = np.array([colour(c, {}) for c in palette])
            coordinates = np.linspace(0, len(stops) - 1, 256)
            data = np.ones((256, 4), dtype=np.uint8) * 255
            for channel in range(3):
                data[:, channel] = (
                    np.interp(coordinates, np.arange(len(stops)), stops[:, channel]) * 255
                )
            self.palette.update(data.tobytes())
            self.palette_key = tuple(palette)
        self.palette.bind()
        gl.glTexParameteri(gl.GL_TEXTURE_2D, gl.GL_TEXTURE_MIN_FILTER, gl.GL_NEAREST)
        gl.glTexParameteri(gl.GL_TEXTURE_2D, gl.GL_TEXTURE_MAG_FILTER, gl.GL_NEAREST)
        target_black = float(settings["blackout"]["enabled"])
        duration = settings["blackout"]["fade_seconds"]
        step = dt / duration if duration else 1.0
        self.blackout += np.clip(target_black - self.blackout, -step, step)
        gl.glBindFramebuffer(gl.GL_FRAMEBUFFER, 0)
        gl.glViewport(0, 0, *self.context.size)
        half = look["halftone"]
        self.post.use(
            output_size=self.context.size,
            fade=fade,
            pixel=look["pixel_size"] if look["style"] == "pixel" else 1.0,
            depth=0.0 if look["colour_depth"] == "full" else look["colour_depth"],
            dither=float(look["dither"]),
            brightness=look["brightness"],
            contrast=look["contrast"],
            saturation=look["saturation"],
            blackout=float(self.blackout),
            style={"none": 0.0, "pixel": 1.0, "halftone": 2.0}[look["style"]],
            dot_size=half["dot_size"] * (1 + half["audio_pulse"] * audio["level"]),
            angle=half["angle"] * np.pi / 180,
            shape=float(["dot", "line", "diamond"].index(half["shape"])),
            ink_style=float(["mono", "duotone", "cmyk"].index(half["style"])),
            ink=colour(half["ink"], settings["theme"]),
            paper=colour(half["paper"], settings["theme"]),
            palette_count=256.0,
        )
        for unit, (uniform, texture) in enumerate(
            (
                ("image", self.targets[0].texture),
                ("other", self.targets[1].texture),
                ("palette", self.palette),
            )
        ):
            texture.bind(unit)
            gl.glUniform1i(gl.glGetUniformLocation(self.post.id, uniform), unit)
            if unit < 2:
                gl.glTexParameteri(gl.GL_TEXTURE_2D, gl.GL_TEXTURE_MIN_FILTER, gl.GL_NEAREST)
                gl.glTexParameteri(gl.GL_TEXTURE_2D, gl.GL_TEXTURE_MAG_FILTER, gl.GL_NEAREST)
        self.flipped.draw(self.post)

    def close(self):
        if self.mirror is not None:
            self.mirror.close()
        self.media.close()
        for resource in [
            *self.programs.values(),
            self.post,
            self.copy,
            self.points,
            self.quad,
            self.flipped,
            *self.targets,
            *self.history,
            *self.gallery_history,
            *self.scope_history,
            self.palette,
            self.waveform,
            self.spectrum,
            self.blank,
            *(texture for _, texture in self.textures.values()),
        ]:
            resource.close()
        api().glDeleteBuffers(1, [self.point_buffer])
