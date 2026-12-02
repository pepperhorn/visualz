"""Published JSON contracts; colours use #RRGGBB[AA] or @theme-name.

Channel indices are zero-based. Sizes/offsets are output pixels; times are seconds
unless named minutes. Stage dimensions and modes.*.quality accept 'auto',
meaning use the resolved profile default from schema.profiles (unknown detection
falls back to low). State carries schema_version; schema.migrations runs on load.
Partial objects are merged before validating the full state.
"""

import json
from copy import deepcopy
from importlib.resources import files

from jsonschema import Draft202012Validator

NAMES = ("settings", "scene", "overlay", "picture_set", "now_playing", "asset", "logo_loop", "live_scene")
SCHEMAS = {
    name: json.loads(files(__package__).joinpath(f"{name}.json").read_text()) for name in NAMES
}

VALIDATORS = {name: Draft202012Validator(schema) for name, schema in SCHEMAS.items()}
PALETTE_PRESETS = json.loads(files(__package__).joinpath("palettes.json").read_text())
_DEFAULTS = json.loads(files(__package__).joinpath("defaults.json").read_text())

_DEFAULTS["settings"]["palettes"].update(PALETTE_PRESETS)


def defaults():
    """Return an independent first-run state."""
    return deepcopy(_DEFAULTS)


def validate(name, value):
    """Raise ValueError with readable paths; return an independent valid value."""
    errors = sorted(VALIDATORS[name].iter_errors(value), key=lambda e: str(list(e.path)))
    if errors:
        raise ValueError(
            "; ".join(f"{name}.{'.'.join(map(str, e.path))}: {e.message}" for e in errors)
        )
    return deepcopy(value)


def scene_asset_paths(scene):
    """Only typed asset fields are references; text and variables are content."""
    paths = set()
    background = scene.get("background") or {}
    if background.get("type") == "image":
        paths.add(background["asset"])
    for layer in scene.get("layers") or []:
        if layer["type"] == "image":
            paths.add(layer["image"]["asset"])
        texts = layer.get("texts", [])
        if layer["type"] == "credits":
            texts = [layer["text"]]
        paths.update(text["font_asset"] for text in texts if text.get("font_asset"))
    return paths
