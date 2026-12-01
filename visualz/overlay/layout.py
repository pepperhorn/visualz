"""Pillow element layout shared by previews and stage textures."""

from functools import lru_cache
from pathlib import Path
import math
import re

from PIL import Image, ImageColor, ImageDraw, ImageFont

from visualz.schema import defaults

FONTS = Path(__file__).resolve().parents[1] / "fonts"
THEME = defaults()["settings"]["theme"]


def asset_path(data_dir, name):
    root = Path(data_dir).resolve()
    path = (root / name).resolve()
    if not path.is_relative_to(root / "assets"):
        raise ValueError("Asset must be inside data/assets")
    return path


def colour(value, theme):
    if value.startswith("@"):
        value = theme[value[1:]]
    return ImageColor.getcolor(value, "RGBA")


@lru_cache(maxsize=128)
def font_file(family, weight=400):
    key = re.sub(r"[^a-z0-9]", "", family.lower())
    directory = FONTS / key
    paths = sorted(directory.glob("*.ttf"))
    if not paths:
        paths = sorted((FONTS / "poppins").glob("*.ttf"))
    weights = {
        "Thin": 100,
        "ExtraLight": 200,
        "Light": 300,
        "Regular": 400,
        "Medium": 500,
        "SemiBold": 600,
        "Bold": 700,
        "ExtraBold": 800,
        "Black": 900,
    }

    def distance(path):
        return abs(weights.get(path.stem.split("-")[-1], 400) - weight)

    return min(paths, key=distance)


def load_font(block, data_dir):
    size = max(1, round(block["size"]))
    path = (
        asset_path(data_dir, block["font_asset"])
        if block.get("font_asset")
        else font_file(block["font"], block.get("weight", 400))
    )
    try:
        font = ImageFont.truetype(str(path), size)
    except OSError:
        font = ImageFont.truetype(str(font_file("Poppins")), size)
    try:
        axes = font.get_variation_axes()
    except OSError:  # Static TTF/OTF faces have no variation table.
        axes = None
    if axes:
        font.set_variation_by_axes(
            [
                max(a["minimum"], min(a["maximum"], block.get("weight", 400)))
                if a["name"] == b"Weight"
                else a["default"]
                for a in axes
            ]
        )
    return font


def text_image(block, variables, theme, data_dir):
    text = re.sub(r"\{\{\s*(\w+)\s*\}\}", lambda m: str(variables.get(m[1], "")), block["text"])
    if block.get("uppercase"):
        text = text.upper()
    font = load_font(block, data_dir)
    spacing = block.get("letter_spacing", 0)
    stroke = round(block.get("outline_width", 1)) if block.get("outline") else 0
    padding = round(block.get("padding", 0))
    sx = round(block.get("shadow_x", 2)) if block.get("shadow") else 0
    sy = round(block.get("shadow_y", 2)) if block.get("shadow") else 0
    lines = text.split("\n")
    # Glyph boxes include bearings, accents, outline, shadow and negative tracking.
    runs, boxes = [], []
    ascent, descent = font.getmetrics()
    for index, line in enumerate(lines):
        x, run = 0.0, []
        for char in line:
            y = index * (ascent + descent)
            box = font.getbbox(char, stroke_width=stroke)
            boxes.append((x + box[0], y + box[1], x + box[2], y + box[3]))
            run.append((x, y, char))
            x += font.getlength(char) + spacing
        runs.append(run)
    if not boxes:
        return Image.new("RGBA", (1, 1))
    left = math.floor(min(b[0] for b in boxes)) + min(0, sx)
    top = math.floor(min(b[1] for b in boxes)) + min(0, sy)
    right = math.ceil(max(b[2] for b in boxes)) + max(0, sx)
    bottom = math.ceil(max(b[3] for b in boxes)) + max(0, sy)
    width, height = max(1, right - left + 2 * padding), max(1, bottom - top + 2 * padding)
    # Oversized free-form text must not allocate unbounded stage textures.
    width, height = min(width, 2048), min(height, 2048)
    image = Image.new(
        "RGBA",
        (width, height),
        colour(block["background"], theme) if block.get("background") else (0, 0, 0, 0),
    )
    draw = ImageDraw.Draw(image)
    for run in runs:
        if not run:
            continue
        line_right = max(x + font.getbbox(c)[2] for x, _, c in run)
        extra = max(0, right - max(0, sx) - line_right)
        align = block.get("align", "left")
        offset = extra if align == "right" else extra / 2 if align == "centre" else 0
        for x, y, char in run:
            pos = (x - left + padding + offset, y - top + padding)
            if block.get("shadow"):
                draw.text(
                    (pos[0] + sx, pos[1] + sy),
                    char,
                    font=font,
                    fill=colour(block["shadow"], theme),
                    stroke_width=stroke,
                )
            draw.text(
                pos,
                char,
                font=font,
                fill=colour(block["colour"], theme),
                stroke_width=stroke,
                stroke_fill=colour(block["outline"], theme) if block.get("outline") else None,
            )
    return image


def position(anchor, image_size, size, x=0, y=0, margin=0):
    width, height = size
    w, h = image_size
    left = width - w - margin if anchor.endswith("right") else margin
    top = height - h - margin if anchor.startswith("bottom") else margin
    if anchor == "centre":
        left, top = (width - w) / 2, (height - h) / 2
    elif anchor == "lower-third":
        left, top = margin, height * 0.72 - h / 2
    return round(left + x), round(top + y)


def logo_image(path, logo, cap=512):
    with Image.open(path) as source:
        image = source.convert("RGBA")
    edge = min(cap, max(1, round(logo["size"])))
    scale = edge / max(image.size)
    return image.resize(
        tuple(max(1, round(v * scale)) for v in image.size), Image.Resampling.LANCZOS
    )
