# test_display_unpaired.py: the cluster node's screen for two blank boards
#
# Copyright (c) 2026 Armstrong Subero
# SPDX-License-Identifier: Apache-2.0

import os
import sys

S = sys.argv[1]
OUT = sys.argv[2] if len(sys.argv) > 2 else "."
PREFIX = os.environ.get("ECU_PREFIX", "ecu")

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "..", "panel"))

from canbus import Bus, provision
from lcd_model import Lcd
import panel_protocol as proto

bus = Bus(S + "/baoemu/python")

def setup(chip):
    for p in ("PB1", "PB2", "PB3", "PB11", "PB12"):
        chip.set_input(p, 1)

    chip.adc_set_mv(0, 800)


eng = bus.add(S + "/build/" + PREFIX + "_engine.elf", setup=setup)
clu = bus.add(S + "/build/" + PREFIX + "_cluster.elf")
lcd = Lcd(clu)


def send(data, gap_ms=20):
    for b in data:
        eng.uart_send(bytes([b]))
        bus.run_ms(gap_ms)


def shot(name):
    lcd.save(os.path.join(OUT, "screen_" + name + ".png"))

    line = [l for l in clu.console().strip().split("\n") if "km/h" in l]

    print("%-12s %s" % (name, line[-1].strip() if line else "no status line yet"),
          flush=True)


bus.run_ms(1700)
shot("0_unpaired")
print("--- cluster console"); print(clu.console().strip())
