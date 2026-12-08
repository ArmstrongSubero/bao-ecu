# make_cluster_font.py: makes cluster_font.h for the Bao ECU cluster display
#
# Copyright (c) 2026 Armstrong Subero
# SPDX-License-Identifier: Apache-2.0
#
# Renders three sizes of the Inter typeface (SIL Open Font License 1.1) to 4
# bit per pixel glyphs, and the direction table for the dial ticks.

import math
import sys

from PIL import Image, ImageDraw, ImageFont

FOLDER = sys.argv[1]
OUT = sys.argv[2]

FONTS = (
    ("font_small", "Inter-Medium.otf", 15, 32, 126),
    ("font_medium", "Inter-SemiBold.otf", 22, 32, 126),
    ("font_big", "Inter-Light.otf", 50, 48, 57),
)

TICKS = 80


def render(name, file, size, first, last):
    font = ImageFont.truetype(FOLDER + "/" + file, size)
    ascent, descent = font.getmetrics()
    chars = [chr(c) for c in range(first, last + 1)]
    top = min(font.getbbox(ch)[1] for ch in chars if ch != " ")
    bottom = max(font.getbbox(ch)[3] for ch in chars if ch != " ")
    height = bottom - top
    digit_w = max(int(math.ceil(font.getlength(d))) for d in "0123456789")
    widths, offsets, data = [], [], []

    for ch in chars:
        adv = int(math.ceil(font.getlength(ch)))

        if ch.isdigit():
            adv = digit_w

        adv = max(adv, 1)
        img = Image.new("L", (adv, height), 0)
        box = font.getbbox(ch)
        ink = box[2] - box[0]
        x = (adv - ink) // 2 - box[0] if ch.isdigit() else 0

        ImageDraw.Draw(img).text((x, -top), ch, font=font, fill=255)

        nibbles = [(p + 8) // 17 for p in img.getdata()]

        if len(nibbles) % 2:
            nibbles.append(0)

        offsets.append(len(data))
        widths.append(adv)

        for i in range(0, len(nibbles), 2):
            data.append((nibbles[i] << 4) | nibbles[i + 1])

    return name, first, len(chars), height, widths, offsets, data


def table(name, ctype, values, per_line):
    lines = ["static const %s %s[%d] = {" % (ctype, name, len(values))]

    for i in range(0, len(values), per_line):
        row = ", ".join(str(v) for v in values[i:i + per_line])

        lines.append("    " + row + ",")

    lines.append("};")

    return "\n".join(lines)


out = ["""/*
 * File: cluster_font.h
 * Author: Armstrong Subero
 *
 * Description: Glyphs and dial directions for the Bao ECU cluster
 * display. Made by tests/make_cluster_font.py, do not edit by hand.
 *
 * The glyphs are the Inter typeface, Copyright (c) 2016 The Inter
 * Project Authors, SIL Open Font License 1.1. 4 bits per pixel, row by
 * row, high nibble first, each glyph padded to a whole byte.
 */

#ifndef CLUSTER_FONT_H
#define CLUSTER_FONT_H

#include <stdint.h>

typedef struct {
    uint8_t first;
    uint8_t count;
    uint8_t height;
    const uint8_t *widths;
    const uint16_t *offsets;
    const uint8_t *data;
} cluster_font_t;
"""]

for spec in FONTS:
    name, first, count, height, widths, offsets, data = render(*spec)

    out.append(table(name + "_widths", "uint8_t", widths, 16))
    out.append(table(name + "_offsets", "uint16_t", offsets, 12))
    out.append(table(name + "_data", "uint8_t", data, 20))

    out.append("static const cluster_font_t %s = {\n    %d, %d, %d, "
               "%s_widths, %s_offsets, %s_data\n};" % (
                   name, first, count, height, name, name, name))

    print(name, "height", height, "widest", max(widths), "bytes", len(data))

cos, sin = [], []

for k in range(2 * TICKS + 1):
    a = math.radians(225.0 - 270.0 * k / (2 * TICKS))

    cos.append(int(round(math.cos(a) * 16384)))
    sin.append(int(round(math.sin(a) * 16384)))

out.append("/* Dial directions in Q14: 225 degrees down to -45 degrees in"
           " %d half ticks */\n#define DIAL_TICKS %d" % (2 * TICKS, TICKS))

out.append(table("dial_cos", "int16_t", cos, 10))
out.append(table("dial_sin", "int16_t", sin, 10))
out.append("#endif\n")
open(OUT, "w").write("\n\n".join(out))
