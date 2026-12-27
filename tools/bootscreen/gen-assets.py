#!/usr/bin/env python3
"""Writes assets.h for bootscreen.c: the logo with the title, where the
installer's boot logo (/usr/prog/logo.jpeg) has them, and the letters of the
status line.

Usage: python3 gen-assets.py "UbuntuSans[wdth,wght].ttf" > assets.h
Needs Pillow. The font is the boot logo's, from fonts/variable in
https://github.com/canonical/Ubuntu-Sans-fonts
"""
import pathlib
import re
import sys

from PIL import Image, ImageChops, ImageDraw, ImageFont

WIDTH, HEIGHT = 800, 480
SS = 4
LOGO_WIDTH = 380
GAP = 34
TEXT_H = 28
GLYPH_LEFT = 2
SVG = (pathlib.Path(__file__).resolve().parents[2] / "fs" / "usr" / "data" / "config"
       / ".theme" / "sidebar-logo.svg")


def logo_mask():
    svg = SVG.read_text()
    vx, vy, vw, vh = [float(v) for v in re.search(r"viewBox=['\"]([^'\"]+)", svg).group(1).split()]
    scale = LOGO_WIDTH * SS / vw
    height = round(LOGO_WIDTH * vh / vw)
    mask = Image.new("1", (LOGO_WIDTH * SS, height * SS))
    for sub in re.split(r"[Zz]", re.search(r"\sd=['\"]([^'\"]+)", svg).group(1)):
        points = [((float(x) - vx) * scale, (float(y) - vy) * scale)
                  for x, y in re.findall(r"[ML]\s*([-\d.]+)[ ,]+([-\d.]+)", sub)]
        if len(points) > 2:
            layer = Image.new("1", mask.size)
            ImageDraw.Draw(layer).polygon(points, fill=1)
            mask = ImageChops.logical_xor(mask, layer)
    return mask.convert("L").resize((LOGO_WIDTH, height), Image.LANCZOS)


def array(name, data, kind="uint8_t"):
    rows = [",".join(map(str, data[i:i + 32])) for i in range(0, len(data), 32)]
    return "static const %s %s[] = {\n%s\n};" % (kind, name, ",\n".join(rows))


def main():
    title, status = (ImageFont.truetype(sys.argv[1], size) for size in (46, 22))
    logo = logo_mask()
    left, top, right, bottom = title.getbbox("OpenCreator")
    y = (HEIGHT - logo.height - GAP - (bottom - top)) // 2
    picture = Image.new("L", (WIDTH, HEIGHT))
    picture.paste(logo, ((WIDTH - logo.width) // 2, y))
    ImageDraw.Draw(picture).text(((WIDTH - (right - left)) // 2 - left, y + logo.height + GAP - top),
                                 "OpenCreator", font=title, fill=255)
    box = picture.getbbox()
    runs = []
    for value in picture.crop(box).tobytes():
        if runs and runs[-1][1] == value and runs[-1][0] < 255:
            runs[-1][0] += 1
        else:
            runs.append([1, value])

    letters = [chr(c) for c in range(32, 127)]
    width = max(status.getbbox(c)[2] for c in letters) + 2 * GLYPH_LEFT
    glyphs = b""
    for letter in letters:
        cell = Image.new("L", (width, TEXT_H))
        ImageDraw.Draw(cell).text((GLYPH_LEFT, 0), letter, font=status, fill=255)
        glyphs += cell.tobytes()

    print("/* Made by gen-assets.py. The letters are from the Ubuntu Sans font. */")
    for name, value in (("LOGO_X", box[0]), ("LOGO_Y", box[1]), ("LOGO_W", box[2] - box[0]),
                        ("LOGO_H", box[3] - box[1]), ("GLYPH_W", width), ("GLYPH_LEFT", GLYPH_LEFT),
                        ("TEXT_H", TEXT_H)):
        print("#define %s %d" % (name, value))
    print(array("LOGO", [v for run in runs for v in run]))
    print(array("ADVANCE", [round(status.getlength(c)) for c in letters]))
    print(array("GLYPHS", glyphs))


if __name__ == "__main__":
    main()
