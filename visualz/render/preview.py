"""Isolated ES 2 composite preview; never creates a Store or changes live GL."""

import ctypes
import json
import os
import subprocess
import sys
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace


def render_scene(state, data_dir, elapsed, size=(640, 360)):
    env = {**os.environ, "PYOPENGL_PLATFORM": "egl"}
    result = subprocess.run(
        [sys.executable, "-m", "visualz.render.preview"],
        input=json.dumps(
            dict(state=state, data_dir=str(data_dir), elapsed=elapsed, size=size), allow_nan=False
        ).encode(),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env=env,
        timeout=20,
    )
    if result.returncode:
        raise RuntimeError("Offscreen scene preview unavailable")
    return result.stdout


class Offscreen:
    """Private EGL pbuffer. Runs only in the preview subprocess."""

    def __init__(self, size):
        self.size = size
        self.egl = egl = ctypes.CDLL("libEGL.so.1")
        pointer, integer = ctypes.c_void_p, ctypes.c_int
        signatures = {
            "eglGetDisplay": (pointer, [pointer]),
            "eglGetProcAddress": (pointer, [ctypes.c_char_p]),
            "eglInitialize": (integer, [pointer, pointer, pointer]),
            "eglBindAPI": (integer, [integer]),
            "eglChooseConfig": (integer, [pointer, pointer, pointer, integer, pointer]),
            "eglCreatePbufferSurface": (pointer, [pointer, pointer, pointer]),
            "eglCreateContext": (pointer, [pointer, pointer, pointer, pointer]),
            "eglMakeCurrent": (integer, [pointer, pointer, pointer, pointer]),
            "eglDestroySurface": (integer, [pointer, pointer]),
            "eglDestroyContext": (integer, [pointer, pointer]),
            "eglTerminate": (integer, [pointer]),
        }
        for name, (result, args) in signatures.items():
            function = getattr(egl, name)
            function.restype, function.argtypes = result, args
        # Mesa hosts support surfaceless EGL; the default supports native drivers.
        self.display = egl.eglGetDisplay(None)
        if not egl.eglInitialize(self.display, None, None):
            address = egl.eglGetProcAddress(b"eglGetPlatformDisplayEXT")
            if not address:
                raise RuntimeError("EGL display unavailable")
            get_display = ctypes.CFUNCTYPE(pointer, integer, pointer, pointer)(address)
            self.display = get_display(0x31DD, None, None)
            if not egl.eglInitialize(self.display, None, None):
                raise RuntimeError("EGL initialization failed")
        egl.eglBindAPI(0x30A0)
        config, count = pointer(), integer()
        attrs = (integer * 13)(
            0x3033, 1, 0x3040, 4, 0x3024, 8, 0x3023, 8, 0x3022, 8, 0x3021, 8, 0x3038
        )
        if (
            not egl.eglChooseConfig(
                self.display, attrs, ctypes.byref(config), 1, ctypes.byref(count)
            )
            or not count.value
        ):
            raise RuntimeError("EGL ES2 configuration unavailable")
        self.surface = egl.eglCreatePbufferSurface(
            self.display, config, (integer * 5)(0x3057, size[0], 0x3056, size[1], 0x3038)
        )
        self.context = egl.eglCreateContext(
            self.display, config, None, (integer * 3)(0x3098, 2, 0x3038)
        )
        if (
            not self.surface
            or not self.context
            or not egl.eglMakeCurrent(self.display, self.surface, self.surface, self.context)
        ):
            raise RuntimeError("EGL context unavailable")

    def close(self):
        self.egl.eglMakeCurrent(self.display, None, None, None)
        self.egl.eglDestroyContext(self.display, self.context)
        self.egl.eglDestroySurface(self.display, self.surface)
        self.egl.eglTerminate(self.display)


def frame(state, data_dir, elapsed, size=(640, 360)):
    import time
    import numpy as np
    from PIL import Image
    from visualz.audio.analysis import neutral
    from visualz.gl import api
    from visualz.overlay import Overlay
    from visualz.render import Engine
    from visualz.state.runtime import Runtime

    context = Offscreen(size)
    runtime = Runtime()
    store = SimpleNamespace(data_dir=Path(data_dir), runtime=runtime, submit=lambda patch: None)
    camera = SimpleNamespace(photos=lambda key: [])
    engine = Engine(context, store, None, camera)
    overlay = Overlay(context, data_dir)
    try:
        state["settings"]["auto_cycle"]["enabled"] = False
        state["settings"]["fade_seconds"] = 0
        # Previews start independently at a neutral, deterministic generator phase.
        engine.clock = elapsed * state["settings"]["look"]["speed"]
        engine.motion.tick(
            elapsed,
            neutral(),
            state["settings"]["look"]["speed"],
            state["settings"]["look"]["reactivity"],
        )
        background = state["live_scene"]["background"] or {}
        if background.get("type") == "image":
            engine._resize(state["settings"])
            engine.media.request(
                [dict(asset=background["asset"], type="picture")], engine.size, "fill", {}
            )
            deadline = time.monotonic() + 5
            while background["asset"] not in engine.media.ready:
                if engine.media.failed[1] or time.monotonic() > deadline:
                    raise ValueError("Cannot load preview background")
                time.sleep(0.01)
        mode = state["settings"]["mode"]
        items = state["picture_sets"].get(state["settings"]["picture_set"], {}).get("items", [])
        if background.get("type", "generator") == "generator" and (
            (mode == "gallery" and items)
            or (mode == "kaleido" and state["settings"]["source_asset"])
        ):
            engine._resize(state["settings"])
            deadline = time.monotonic() + 5
            while not engine._gallery(state, neutral(), elapsed, mode)[-1]:
                if engine.media.failed[1] or time.monotonic() > deadline:
                    raise ValueError("Cannot load preview generator source")
                time.sleep(0.01)
        engine.draw(state, neutral(), elapsed)
        overlay.timelines.update(state["live_scene"], 0)
        overlay.draw(state, elapsed)
        pixels = np.empty((size[1], size[0], 4), dtype=np.uint8)
        gl = api()
        gl.glReadPixels(0, 0, *size, gl.GL_RGBA, gl.GL_UNSIGNED_BYTE, pixels)
        output = BytesIO()
        from PIL import ImageOps

        image = ImageOps.contain(Image.fromarray(pixels[::-1]), (640, 360))
        canvas = Image.new("RGBA", (640, 360), "#000000")
        canvas.paste(image, ((640 - image.width) // 2, (360 - image.height) // 2))
        canvas.save(output, "PNG")
        return output.getvalue()
    finally:
        overlay.close()
        engine.close()
        context.close()


if __name__ == "__main__":
    args = json.load(sys.stdin)
    sys.stdout.buffer.write(
        frame(args["state"], args["data_dir"], args["elapsed"], tuple(args.get("size", (640, 360))))
    )
