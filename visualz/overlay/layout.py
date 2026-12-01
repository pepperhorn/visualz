"""Pillow element layout shared by previews and stage textures."""

from functools import lru_cache
from pathlib import Path
import math
import re

from PIL import Image, ImageColor, ImageDraw, ImageFont

from visualz.schema import defaults

FONTS = Path(__file__).resolve().parents[1] / "fonts"
THEME = defaults()["settings"]["theme"]

# Bounds apply before font work as well as to the resulting texture.
MAX_TEXT_CHARS = 4096
MAX_TRACKED_GLYPHS = 128
MAX_TEXT_EDGE = 2048


def asset_path(data_dir, name):
    root = Path(data_dir).resolve()
    path = (root / name).resolve()
    if not path.is_relative_to(root / "assets"):
        raise ValueError("Asset must be inside data/assets")
    return path


def colour(value, theme):
    value = value.rstrip("\n")
    if value.startswith("@"):
        value = theme[value[1:]].rstrip("\n")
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


def expand_text(source, variables):
    parts, remaining, end = [], MAX_TEXT_CHARS, 0
    for match in re.finditer(r"\{\{\s*(\w+)\s*\}\}", source[:MAX_TEXT_CHARS]):
        literal = source[end : match.start()][:remaining]
        parts.append(literal)
        remaining -= len(literal)
        value = str(variables.get(match[1], ""))[:remaining]
        parts.append(value)
        remaining -= len(value)
        end = match.end()
        if not remaining:
            break
    parts.append(source[end : end + remaining])
    return "".join(parts)


def text_image(block, variables, theme, data_dir):
    text = expand_text(block["text"], variables)
    if block.get("uppercase"):
        text = text.upper()[:MAX_TEXT_CHARS]
    font = load_font(block, data_dir)
    spacing = block.get("letter_spacing", 0)
    stroke = round(block.get("outline_width", 1)) if block.get("outline") else 0
    padding = round(block.get("padding", 0))
    sx = round(block.get("shadow_x", 2)) if block.get("shadow") else 0
    sy = round(block.get("shadow_y", 2)) if block.get("shadow") else 0
    ascent, descent = font.getmetrics()
    line_height = max(1, ascent + descent)
    width_limit = max(1, MAX_TEXT_EDGE - 2 * padding - abs(sx))
    rows, tracked_left = [], MAX_TRACKED_GLYPHS
    for index, line in enumerate(text.split("\n", MAX_TEXT_EDGE // line_height + 1)):
        y = index * line_height
        if y >= MAX_TEXT_EDGE - 2 * padding - abs(sy):
            break
        if not line:
            continue
        if spacing:
            run, boxes, x = [], [], 0.0
            for char in line[:tracked_left]:
                box = font.getbbox(char, stroke_width=stroke)
                boxes.append((x + box[0], box[1], x + box[2], box[3]))
                run.append((x, char))
                x += font.getlength(char) + spacing
                if abs(x) >= width_limit:
                    break
            tracked_left -= len(run)
            if not boxes:
                break
            bounds = (
                min(b[0] for b in boxes),
                min(b[1] for b in boxes),
                max(b[2] for b in boxes),
                max(b[3] for b in boxes),
            )
        else:
            # Whole-line shaping avoids per-glyph FreeType calls for ordinary titles.
            high = min(32, len(line))
            bounds = font.getbbox(line[:high], stroke_width=stroke)
            while high < len(line) and bounds[2] - bounds[0] <= width_limit:
                high = min(len(line), high * 2)
                bounds = font.getbbox(line[:high], stroke_width=stroke)
            line = line[:high]
            if bounds[2] - bounds[0] > width_limit:
                low = 1
                while low < high:
                    middle = (low + high + 1) // 2
                    box = font.getbbox(line[:middle], stroke_width=stroke)
                    if box[2] - box[0] <= width_limit:
                        low = middle
                    else:
                        high = middle - 1
                line = line[:low]
                bounds = font.getbbox(line, stroke_width=stroke)
            run = [(0, line)]
        rows.append((y, run, bounds))
    if not rows:
        return Image.new("RGBA", (1, 1))
    content_width = max(math.ceil(b[2] - b[0]) for _, _, b in rows)
    top = math.floor(min(y + b[1] for y, _, b in rows)) + min(0, sy)
    bottom = math.ceil(max(y + b[3] for y, _, b in rows)) + max(0, sy)
    size = (
        min(MAX_TEXT_EDGE, max(1, content_width + 2 * padding + abs(sx))),
        min(MAX_TEXT_EDGE, max(1, bottom - top + 2 * padding)),
    )
    image = Image.new(
        "RGBA",
        size,
        colour(block["background"], theme) if block.get("background") else (0, 0, 0, 0),
    )
    fill_mask, outline_mask, shadow_mask = [Image.new("L", size) for _ in range(3)]
    fill_draw, outline_draw, shadow_draw = map(
        ImageDraw.Draw, (fill_mask, outline_mask, shadow_mask)
    )
    align = block.get("align", "left")
    for y, run, bounds in rows:
        extra = content_width - (bounds[2] - bounds[0])
        offset = extra if align == "right" else round(extra / 2) if align == "centre" else 0
        for x, value in run:
            pos = (x - bounds[0] + padding - min(0, sx) + offset, y - top + padding)
            if block.get("shadow"):
                shadow_draw.text(
                    (pos[0] + sx, pos[1] + sy),
                    value,
                    font=font,
                    fill=255,
                    stroke_width=stroke,
                    stroke_fill=255,
                )
            if stroke:
                outline_draw.text(
                    pos, value, font=font, fill=0, stroke_width=stroke, stroke_fill=255
                )
            fill_draw.text(pos, value, font=font, fill=255)
    for mask, value in (
        (shadow_mask, block.get("shadow")),
        (outline_mask, block.get("outline")),
        (fill_mask, block["colour"]),
    ):
        if value:
            rgba = colour(value, theme)
            layer = Image.new("RGBA", size, rgba)
            layer.putalpha(mask.point(lambda coverage: round(coverage * rgba[3] / 255)))
            image.alpha_composite(layer)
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
