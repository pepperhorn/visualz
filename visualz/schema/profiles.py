"""Profile defaults shared by T2 and media; auto resolves to detection or low.

pi_model='pi2' selects the low profile's smaller internal target. High internal
resolution follows output; callers still honour explicit settings dimensions and
per-mode quality. Output sizing detects the host before GL is available.
"""

from copy import deepcopy
from pathlib import Path
import platform
import re

PROFILES = {
    "low": dict(
        output=(1280, 720),
        internal=(480, 270),
        pi2_internal=(320, 180),
        target_fps=30,
        quality="low",
        clip_size=(480, 270),
        clip_fps=15,
        logo_size=192,
        logo_fps=10,
        logo_frames=100,
        picture_size=2048,
        archive_bytes=64 * 1024 * 1024,
    ),
    "high": dict(
        output=(1920, 1080),
        internal="output",
        target_fps=60,
        quality="high",
        clip_size=(1280, 720),
        clip_fps=30,
        logo_size=512,
        logo_fps=30,
        logo_frames=300,
        picture_size=4096,
        archive_bytes=384 * 1024 * 1024,
    ),
}


def resolve_profile(requested="auto", detected=None):
    name = detected if requested == "auto" else requested
    if not isinstance(name, str) or name not in PROFILES:
        name = "low"
    return name


def profile_defaults(profile="low", output=None, pi_model=None):
    values = deepcopy(PROFILES[resolve_profile(profile)])
    output = tuple(output or values["output"])
    values["output"] = output
    if values["internal"] == "output":
        values["internal"] = tuple(min(v, cap) for v, cap in zip(output, (1920, 1080)))
    elif pi_model == "pi2":
        values["internal"] = values["pi2_internal"]
    return values


def host_profile():
    """Conservative pre-GL default; the renderer still qualifies GPU quality."""
    return "high" if platform.machine().lower() in ("x86_64", "amd64", "i386", "i686") else "low"


def connector_modes():
    """Read a single connected display; leave multi-display selection to SDL."""
    connected = []
    for status in Path("/sys/class/drm").glob("card*-*/status"):
        try:
            if status.read_text().strip() == "connected":
                connected.append((status.parent / "modes").read_text().splitlines())
        except OSError:
            continue
    return connected[0] if len(connected) == 1 else []


def output_size(modes, fallback=(1920, 1080)):
    """Prefer progressive mode names within the output cap, then interlaced."""
    sizes = []
    for mode in modes:
        match = re.fullmatch(r"(\d+)x(\d+)(i?)", mode)
        if match:
            width, height = map(int, match.group(1, 2))
            if 0 < width <= 1920 and 0 < height <= 1080:
                sizes.append((not bool(match[3]), width * height, width, height))
    return max(sizes)[2:] if sizes else fallback


def stage_size(settings, detected=None):
    name = resolve_profile(settings["hardware_profile"], detected or host_profile())
    defaults = profile_defaults(name)
    if name == "high" and "auto" in (settings["stage"]["width"], settings["stage"]["height"]):
        defaults["output"] = output_size(connector_modes(), defaults["output"])
    stage = settings["stage"]
    return tuple(
        default if stage[key] == "auto" else stage[key]
        for key, default in zip(("width", "height"), defaults["output"])
    )


def media_options(settings, runtime):
    name = resolve_profile(
        settings["hardware_profile"], runtime.status().get("stage", {}).get("hardware_profile")
    )
    values = profile_defaults(name)
    return {
        key: values[key]
        for key in ("clip_size", "clip_fps", "logo_size", "logo_fps", "logo_frames", "picture_size")
    }


def archive_limit(settings, runtime):
    return profile_defaults(
        resolve_profile(
            settings["hardware_profile"], runtime.status().get("stage", {}).get("hardware_profile")
        )
    )["archive_bytes"]
