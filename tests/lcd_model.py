# lcd_model.py: a ST7796S panel for baoemu tests
#
# Copyright (c) 2026 Armstrong Subero
# SPDX-License-Identifier: Apache-2.0
#
# Follows the SPI bytes and the RS (DC) pin of a chip and keeps the picture
# the panel would show.

from PIL import Image


class Lcd:
    def __init__(self, chip, dc_pin="PB2", spi=2):
        self.chip = chip
        self.dc_pin = dc_pin
        self.spi = spi
        self.w, self.h = 320, 480
        self.pix = {}
        self.cmd = None
        self.args = []
        self.x0 = self.x1 = self.y0 = self.y1 = 0
        self.x = self.y = 0
        self.high = None
        self.commands = []
        self.bytes = 0

        chip.on_spi(self.on_byte)

    def on_byte(self, inst, cs, value):
        if inst != self.spi:
            return None

        self.bytes += 1

        if not self.chip.pin(self.dc_pin):
            self.cmd = value
            self.args = []
            self.high = None

            self.commands.append(value)

            if value == 0x2C:
                self.x, self.y = self.x0, self.y0

            return None

        if self.cmd == 0x2C:
            if self.high is None:
                self.high = value

                return None

            self.pix[(self.x, self.y)] = (self.high << 8) | value
            self.high = None
            self.x += 1

            if self.x > self.x1:
                self.x = self.x0
                self.y += 1

                if self.y > self.y1:
                    self.y = self.y0

            return None

        self.args.append(value)

        if self.cmd == 0x2A and len(self.args) == 4:
            self.x0 = (self.args[0] << 8) | self.args[1]
            self.x1 = (self.args[2] << 8) | self.args[3]
        elif self.cmd == 0x2B and len(self.args) == 4:
            self.y0 = (self.args[0] << 8) | self.args[1]
            self.y1 = (self.args[2] << 8) | self.args[3]
        elif self.cmd == 0x36 and len(self.args) == 1:
            if value & 0x20:
                self.w, self.h = 480, 320
            else:
                self.w, self.h = 320, 480

        return None

    def save(self, path):
        img = Image.new("RGB", (self.w, self.h), (40, 0, 60))
        px = img.load()

        for (x, y), v in self.pix.items():
            if x < self.w and y < self.h:
                r = (v >> 11) & 31
                g = (v >> 5) & 63
                b = v & 31
                px[x, y] = (r * 255 // 31, g * 255 // 63, b * 255 // 31)

        img.save(path)
