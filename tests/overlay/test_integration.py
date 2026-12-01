import os
from io import BytesIO
from types import SimpleNamespace

import pytest
from aiohttp import FormData
from PIL import Image

from visualz.overlay import render_preview
from visualz.overlay.layout import font_file


async def test_http_preview_uses_current_theme_variables_and_uploaded_assets(api):
    client, store = api
    image = BytesIO()
    Image.new("RGBA", (32, 16), "#12ab34").save(image, "PNG")

    async def upload(content, filename, kind, content_type):
        form = FormData()
        form.add_field("file", content, filename=filename, content_type=content_type)
        response = await client.post(f"/api/assets?kind={kind}", data=form)
        assert response.status == 201
        return (await response.json())["path"]

    logo = await upload(image.getvalue(), "logo.png", "logo", "image/png")
    font = await upload(font_file("VT323").read_bytes(), "custom.ttf", "font", "font/ttf")
    template = store.get()["overlays"]["title-card"]
    template["texts"] = [
        dict(
            text="{{band}}",
            position="top-left",
            font="Poppins",
            font_asset=font,
            size=32,
            colour="@primary",
            background="@background",
            padding=4,
        )
    ]
    template["logo"] = dict(
        asset=logo,
        corner="bottom-right",
        size=32,
        margin=4,
        opacity=1,
    )
    response = await client.put("/api/overlays/title-card", json=template)
    assert response.status == 200

    async def preview(primary, band):
        response = await client.patch(
            "/api/state",
            json={
                "settings": {"theme": {"primary": primary, "background": "#010203"}},
                "now_playing": {"band": band},
            },
        )
        assert response.status == 200
        response = await client.get("/api/overlays/title-card/preview")
        assert response.status == 200
        assert response.content_type == "image/png"
        return Image.open(BytesIO(await response.read())).convert("RGBA")

    first = await preview("#ff0000", "I")
    second = await preview("#0000ff", "MMMM")
    assert first.size == second.size == (640, 360)
    assert second.getpixel((620, 345)) == (18, 171, 52, 255)
    assert first.getpixel((0, 0)) == second.getpixel((0, 0)) == (1, 2, 3, 255)
    assert (255, 0, 0, 255) in {colour for _, colour in first.getcolors(640 * 360)}
    assert (0, 0, 255, 255) in {colour for _, colour in second.getcolors(640 * 360)}
    expected = render_preview(
        template,
        {"band": "MMMM"},
        (640, 360),
        data_dir=store.data_dir,
        theme=store.get()["settings"]["theme"],
    )
    assert second.tobytes() == expected.tobytes()
    template["texts"][0].pop("font_asset")
    fallback = render_preview(
        template,
        {"band": "MMMM"},
        (640, 360),
        data_dir=store.data_dir,
        theme=store.get()["settings"]["theme"],
    )
    assert second.tobytes() != fallback.tobytes()
    assert (await client.get("/api/overlays/missing/preview")).status == 404


@pytest.mark.skipif(not os.environ.get("DISPLAY"), reason="Needs an ES 2 display")
def test_main_draws_boot_control_address_from_runtime(monkeypatch, tmp_path):
    from visualz import __main__ as stage

    boot_keys = []
    real_overlay = stage.Overlay

    class ObservedOverlay(real_overlay):
        def draw(self, state, now):
            super().draw(state, now)
            boot_keys.extend(key for key in self.cache if key[0] == "boot")

    frames = iter([True, False])
    monkeypatch.setattr(stage, "Overlay", ObservedOverlay)
    monkeypatch.setattr(stage.signal, "signal", lambda *_: None)
    monkeypatch.setattr(stage.Context, "running", lambda self: next(frames))
    monkeypatch.setattr(stage.Server, "start", lambda self: None)
    monkeypatch.setattr(stage.socket, "gethostname", lambda: "stage-test")
    monkeypatch.setattr(
        stage.subprocess,
        "run",
        lambda *a, **kw: SimpleNamespace(
            returncode=0,
            stdout="192.0.2.42\n",
        ),
    )
    monkeypatch.setattr(
        stage.sys,
        "argv",
        [
            "visualz",
            "--window",
            "--size",
            "640x360",
            "--port",
            "5216",
            "--data-dir",
            str(tmp_path),
        ],
    )
    assert stage.main() == 0
    assert boot_keys == [
        ("boot", "http://stage-test.local:5216/control\nhttp://192.0.2.42:5216/control")
    ]
