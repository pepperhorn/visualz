"""Scene persistence, independent cue snapshots and legacy compatibility."""

from copy import deepcopy
import json

import pytest

from visualz.schema import defaults, validate
from visualz.schema.migrations import migrate
from visualz.state import Store


def scene(key="act", **fields):
    state = defaults()
    return dict(id=key, name=key, mode="liquid", modes={},
                look=state["settings"]["look"], **fields)


def text_layer():
    return dict(
        id="title", type="text", visible=True,
        texts=defaults()["overlays"]["lower-third"]["texts"], variables={},
        timing=dict(enter=dict(preset="slide-left", seconds=0.4),
                    exit=dict(preset="scale", seconds=0.8), playback="loop",
                    hold_seconds=3, gap_seconds=2),
    )


def test_atomic_cue_resets_and_live_edits_never_change_preset(tmp_path):
    store = Store(tmp_path, debounce=3600)
    try:
        saved = scene(background={"type": "solid", "colour": "#112233"}, layers=[text_layer()])
        store.patch({"scenes": {"act": saved}, "active_overlay": "title-card",
                     "settings": {"blackout": {"enabled": True}}})
        published = []
        store.subscribe(published.append)
        for generation in (1, 2):
            result = store.recall_scene("act")
            assert result["live_scene"]["generation"] == generation
            assert result["live_scene"]["layers"] == saved["layers"]
            assert result["active_overlay"] is None
            assert result["settings"]["blackout"]["enabled"]
        assert len(published) == 2
        frozen = store.snapshot()
        store.patch({"settings": {"look": {"brightness": 0.3}}, "live_scene": {"layers": []}})
        assert store.get()["scenes"]["act"] == saved
        assert len(frozen["live_scene"]["layers"]) == 1
        store.capture_scene("act")
        assert store.get()["scenes"]["act"]["layers"] == []
        assert store.get()["scenes"]["act"]["look"]["brightness"] == 0.3
        store.patch({"settings": {"look": {"brightness": 0.9}}})
        assert store.get()["scenes"]["act"]["look"]["brightness"] == 0.3
        expected = store.get()
    finally:
        store.close()
    store = Store(tmp_path)
    try:
        assert store.get() == expected
        assert not store.runtime.status()["stage"]["state_recovered"]
    finally:
        store.close()


def test_absent_stack_preserves_and_empty_stack_clears(tmp_path):
    store = Store(tmp_path)
    try:
        store.patch({"scenes": {"legacy": scene("legacy"), "empty": scene("empty", layers=[])},
                     "live_scene": {"layers": [text_layer()]}, "active_overlay": "title-card"})
        store.recall_scene("legacy")
        assert store.get()["active_overlay"] == "title-card"
        assert store.get()["live_scene"]["layers"] == [text_layer()]
        store.recall_scene("empty")
        assert store.get()["active_overlay"] is None
        assert store.get()["live_scene"]["layers"] == []
    finally:
        store.close()


def test_template_copies_have_stable_independent_ids(tmp_path):
    store = Store(tmp_path)
    try:
        store.patch({"scenes": {"act": scene(), "other": scene("other")}})
        store.copy_scene_template("act", "lower-third")
        store.copy_scene_template("other", "lower-third")
        first = deepcopy(store.get()["scenes"]["act"]["layers"])
        second = store.get()["scenes"]["other"]["layers"]
        assert first[0]["id"] != second[0]["id"]
        store.transaction(lambda s: s["overlays"].pop("lower-third"))
        store.recall_scene("act")
        store.patch({"live_scene": {"layers": []}})
        assert store.get()["scenes"]["act"]["layers"] == first
        before = store.get()
        with pytest.raises(KeyError):
            store.copy_scene_template("act", "missing")
        assert store.get() == before
    finally:
        store.close()


@pytest.mark.parametrize("change", [
    {"layers": [text_layer(), text_layer()]},
    {"background": {"type": "image", "asset": "assets/missing/image.png"}},
    {"layers": [dict(text_layer(), template_id="missing")]},
    {"layers": [dict(text_layer(), timing={})]},
    {"layers": [dict(text_layer(), visible=1)]},
])
def test_invalid_scene_transaction_rolls_back(tmp_path, change):
    store = Store(tmp_path)
    try:
        before = store.get()
        with pytest.raises(ValueError):
            store.patch({"scenes": {"act": scene(**change)}})
        assert store.get() == before
    finally:
        store.close()


@pytest.mark.parametrize("version", [0, 1, 2, 3])
def test_old_state_upgrade_adds_only_dormant_cue(tmp_path, version):
    old = defaults()
    old.pop("live_scene")
    old["schema_version"] = version
    old["scenes"]["act"] = scene()
    old["active_overlay"] = "title-card"
    (tmp_path / "state.json").write_text(json.dumps(old))
    expected = migrate(old)
    assert "layers" not in expected["scenes"]["act"]
    assert expected["live_scene"] == dict(generation=0, background=None, layers=None)
    store = Store(tmp_path)
    try:
        assert store.get() == expected
    finally:
        store.close()
    assert json.loads((tmp_path / "state.json.bak").read_text()) == old


@pytest.mark.parametrize("preset", ["none", "fade", "slide-left", "slide-right", "slide-up", "slide-down", "scale"])
def test_complete_timing_and_unbounded_stack(preset):
    layer = text_layer()
    layer["timing"]["enter"]["preset"] = preset
    layer["timing"]["exit"]["preset"] = preset
    validate("scene", scene(layers=[dict(layer, id=f"layer-{n}") for n in range(100)]))
    validate("scene", scene(layers=[dict(
        id="credits", type="credits", visible=False, text=layer["texts"][0],
        speed=40, playback="once", gap_seconds=0,
    )]))


def test_image_copy_order_visibility_and_font_references(tmp_path):
    store = Store(tmp_path)
    try:
        assets = {
            key: dict(id=key, path=f"assets/{key}/file.png", original=None,
                      kind=kind, name=key, warnings=[])
            for key, kind in (("logo", "image"), ("font", "font"))
        }
        template = defaults()["overlays"]["lower-third"]
        template["logo"] = dict(asset=assets["logo"]["path"], corner="top-left",
                                size=100, margin=10, opacity=0.8)
        template["texts"][0]["font_asset"] = assets["font"]["path"]
        store.patch({"assets": assets, "scenes": {"act": scene()},
                     "overlays": {"lower-third": template}})
        store.copy_scene_template("act", "lower-third")
        layers = store.get()["scenes"]["act"]["layers"]
        assert [layer["type"] for layer in layers] == ["image", "text"]
        layers.reverse()
        layers[0]["visible"] = False
        store.patch({"scenes": {"act": {"layers": layers}}})
        store.recall_scene("act")
        assert store.get()["live_scene"]["layers"] == layers
        before = store.get()
        with pytest.raises(ValueError, match="missing asset reference"):
            store.transaction(lambda state: state["assets"].pop("font"))
        assert store.get() == before
        with pytest.raises(ValueError, match="missing asset reference"):
            store.transaction(lambda state: state["assets"].pop("logo"))
        assert store.get() == before
    finally:
        store.close()


def test_asset_like_text_is_content_not_a_reference(tmp_path):
    store = Store(tmp_path)
    try:
        layer = text_layer()
        layer["texts"][0]["text"] = "assets/are/just/words"
        layer["variables"]["band"] = "assets/also-words"
        store.patch({"scenes": {"act": scene(layers=[layer])}})
        store.recall_scene("act")
        assert store.get()["live_scene"]["layers"] == [layer]
    finally:
        store.close()
