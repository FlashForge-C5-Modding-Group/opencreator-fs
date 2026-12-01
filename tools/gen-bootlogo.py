#!/usr/bin/env python3
"""Render the boot progress frames that firmware/bootlogo.sh shows, one JPEG
per stage. The logo and title sit where the installer's boot logo
(/usr/prog/logo.jpeg) has them, so a frame only adds the status and the bar.
Drawn at 800x480 and saved a quarter turn counter-clockwise (480x800) for the
portrait framebuffer, like the boot logo.

Usage: python3 tools/gen-bootlogo.py [OUT_DIR]
Needs Pillow.
"""
import os
import re
import sys

from PIL import Image, ImageChops, ImageDraw, ImageFont

WIDTH, HEIGHT = 800, 480
SS = 4
BACKGROUND = (0x15, 0x1A, 0x22)
TEXT = (0xF5, 0xF2, 0xEC)
MUTED = (0x9A, 0xA3, 0xB0)
TRACK = (0x2C, 0x33, 0x3E)
LOGO_WIDTH = 380
BAR_WIDTH, BAR_HEIGHT, BAR_Y = 360, 8, 440
STATUS_Y = 404

# bootlogo.sh shows stage-N.jpg; keep the order in step with it
STAGES = (
    "Starting up",
    "Preparing the system",
    "Starting OpenCreator",
    "Starting services",
    "Starting the touchscreen",
)

# The installer's boot logo title is Ubuntu at its default weight
FONTS = (
    "/usr/share/fonts/truetype/ubuntu/Ubuntu[wdth,wght].ttf",
    "//wsl.localhost/Ubuntu/usr/share/fonts/truetype/ubuntu/Ubuntu[wdth,wght].ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "C:/Windows/Fonts/DejaVuSans.ttf",
)


def font(paths, size):
    path = next((p for p in paths if os.path.exists(p)), None)
    if path is None:
        sys.exit("no font found (%s)" % ", ".join(paths))
    return ImageFont.truetype(path, size)


def parse(svg):
    vb = [float(v) for v in re.search(r"viewBox=['\"]([^'\"]+)", svg).group(1).split()]
    d = re.search(r"\sd=['\"]([^'\"]+)", svg).group(1)
    polys = []
    for sub in re.split(r"[Zz]", d):
        pts = [(float(x), float(y))
               for x, y in re.findall(r"[ML]\s*([-\d.]+)[ ,]+([-\d.]+)", sub)]
        if len(pts) > 2:
            polys.append(pts)
    return vb, polys


def logo_mask(vb, polys, width):
    vx, vy, vw, vh = vb
    height = round(width * vh / vw)
    scale = width * SS / vw
    mask = Image.new("L", (width * SS, height * SS), 0)
    for pts in polys:
        layer = Image.new("L", mask.size, 0)
        ImageDraw.Draw(layer).polygon(
            [((x - vx) * scale, (y - vy) * scale) for x, y in pts], fill=255)
        mask = ImageChops.logical_xor(mask.convert("1"), layer.convert("1")).convert("L")
    return mask.resize((width, height), Image.LANCZOS)


def base(mask, title_font):
    """The boot logo: logo and title, centred as the installer draws them."""
    image = Image.new("RGB", (WIDTH, HEIGHT), BACKGROUND)
    left, top, right, bottom = title_font.getbbox("OpenCreator")
    text_w, text_h = right - left, bottom - top
    gap = 34
    top_y = (HEIGHT - mask.height - gap - text_h) // 2
    image.paste(TEXT, ((WIDTH - mask.width) // 2, top_y,
                       (WIDTH + mask.width) // 2, top_y + mask.height), mask)
    ImageDraw.Draw(image).text(
        ((WIDTH - text_w) // 2 - left, top_y + mask.height + gap - top),
        "OpenCreator", font=title_font, fill=TEXT)
    return image


def bar(image, fraction):
    # Drawn large and scaled down for smooth round ends
    w, h = BAR_WIDTH * SS, BAR_HEIGHT * SS
    layer = Image.new("RGB", (w, h), BACKGROUND)
    draw = ImageDraw.Draw(layer)
    draw.rounded_rectangle((0, 0, w - 1, h - 1), radius=h // 2, fill=TRACK)
    fill = max(h, round(w * fraction))
    draw.rounded_rectangle((0, 0, fill - 1, h - 1), radius=h // 2, fill=TEXT)
    image.paste(layer.resize((BAR_WIDTH, BAR_HEIGHT), Image.LANCZOS),
                ((WIDTH - BAR_WIDTH) // 2, BAR_Y))


def main():
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    out_dir = sys.argv[1] if len(sys.argv) > 1 else os.path.join(
        root, "fs", "usr", "data", "opencreator", "firmware", "bootlogo")
    svg = os.path.join(root, "fs", "usr", "data", "config", ".theme", "sidebar-logo.svg")
    vb, polys = parse(open(svg).read())
    mask = logo_mask(vb, polys, LOGO_WIDTH)
    title_font, status_font = font(FONTS, 46), font(FONTS, 22)
    os.makedirs(out_dir, exist_ok=True)
    for n, status in enumerate(STAGES):
        image = base(mask, title_font)
        draw = ImageDraw.Draw(image)
        left, top, right, _ = status_font.getbbox(status)
        draw.text(((WIDTH - (right - left)) // 2 - left, STATUS_Y - top),
                  status, font=status_font, fill=MUTED)
        bar(image, (n + 1) / (len(STAGES) + 1))
        out = os.path.join(out_dir, "stage-%d.jpg" % n)
        image.transpose(Image.ROTATE_90).save(out, "JPEG", quality=90, optimize=True)
        print(out, os.path.getsize(out))


if __name__ == "__main__":
    main()
