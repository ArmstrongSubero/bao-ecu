# test_display_fleet.py: the cluster node's screen for a board with a fleet
# identity
#
# Copyright (c) 2026 Armstrong Subero
# SPDX-License-Identifier: Apache-2.0

import os
import struct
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

provision(eng, clu)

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


eng.write(0x603C0000, struct.pack("<I", 0x31434642))
eng.write(0x603C1000, struct.pack("<II", 0x31534642, 2))

bus.run_ms(2300)
shot("7_enrolled")

send(proto.speed(0) + proto.body(proto.BODY_PARKING))
bus.run_ms(300)
send(proto.action(proto.SERVICE))
bus.run_ms(900)
shot("8_service")

print("--- engine console"); print(eng.console().strip())
print("--- cluster console"); print(clu.console().strip())

frames = [f for f in bus.frames() if not f["err"]]

print("--- %d frames" % len(frames))
