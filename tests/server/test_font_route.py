"""Bundled browser font delivery stays inside the packaged font directory."""

import pytest
from yarl import URL


async def test_bundled_font(api):
    client, _ = api
    response = await client.get("/fonts/poppins/Poppins-Regular.ttf")
    assert response.status == 200
    assert response.content_type == "font/ttf"
    assert (await response.read()).startswith(b"\x00\x01\x00\x00")
    assert (await client.post("/fonts/poppins/Poppins-Regular.ttf")).status == 405


@pytest.mark.parametrize(
    "path",
    [
        "poppins/OFL.txt",
        "missing.ttf",
        "../server/__init__.py",
        "%2e%2e/server/__init__.py",
        "%2e%2e/schema/defaults.json",
        "poppins/%2e%2e/poppins/Poppins-Regular.ttf",
        "/etc/passwd",
        "poppins/Poppins-Regular.ttf/extra",
    ],
)
async def test_font_route_rejects_non_fonts(api, path):
    client, _ = api
    assert (await client.get(URL("/fonts/" + path, encoded=True))).status == 404
