"""Ordered load-time migrations. Version 0 is the otherwise-current unversioned state.

Append future (from_version, callable) entries; each callable returns a new state.
Unknown newer versions are rejected and quarantined by Store, never overwritten.
"""

from copy import deepcopy

from visualz.schema import PALETTE_PRESETS, defaults

SCHEMA_VERSION = 5


def stamp_version(state):
    state["schema_version"] = 1
    return state


def install_palettes(state):
    for name, colours in PALETTE_PRESETS.items():
        state["settings"]["palettes"].setdefault(name, deepcopy(colours))
    state["schema_version"] = 2
    return state


def install_visual_modes(state):
    catalog = defaults()["settings"]["modes"]
    for mode in ("spectrum-grid", "oscilloscope", "star-tunnel", "ribbons", "beat-mosaic"):
        state["settings"]["modes"].setdefault(mode, catalog[mode])
    state["schema_version"] = 3
    return state


def install_scene_contract(state):
    state["live_scene"] = {"generation": 0, "background": None, "layers": None}
    state["schema_version"] = 4
    return state


def install_camera_positions(state):
    state["settings"].setdefault("camera", defaults()["settings"]["camera"])
    state["schema_version"] = 5
    return state


MIGRATIONS = {
    0: stamp_version, 1: install_palettes, 2: install_visual_modes, 3: install_scene_contract,
    4: install_camera_positions,
}


def migrate(state):
    if not isinstance(state, dict):
        raise ValueError("State must be an object")
    result = deepcopy(state)
    version = result.get("schema_version", 0)
    if isinstance(version, bool) or not isinstance(version, int) or version < 0:
        raise ValueError("Invalid schema_version")
    if version > SCHEMA_VERSION:
        raise ValueError(f"Newer schema_version {version}; supported {SCHEMA_VERSION}")
    while version < SCHEMA_VERSION:
        result = MIGRATIONS[version](result)
        next_version = result.get("schema_version")
        if next_version != version + 1:
            raise ValueError("Migration must advance exactly one version")
        version = next_version
    return result
