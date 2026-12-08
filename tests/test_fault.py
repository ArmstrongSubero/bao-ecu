# test_fault.py: the application on the engine node reads the key vault page
#
# Copyright (c) 2026 Armstrong Subero
# SPDX-License-Identifier: Apache-2.0

import os
import sys

S = sys.argv[1]
PREFIX = os.environ.get("ECU_PREFIX", "ecu")

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "..", "panel"))

from canbus import Bus, provision

bus = Bus(S + "/baoemu/python")

def setup(chip):
    for p in ("PB1", "PB2", "PB3", "PB11"):
        chip.set_input(p, 1)

    chip.adc_set_mv(0, 800)


eng = bus.add(S + "/build/" + PREFIX + "_engine.elf", setup=setup)
clu = bus.add(S + "/build/" + PREFIX + "_cluster.elf")

provision(eng, clu)
bus.run_ms(300)

before = len([f for f in bus.frames() if not f["err"]])

print("before the bug: %d frames" % before)
eng.set_input("PB11", 0)
bus.run_ms(1500)
print("--- engine console"); print(eng.console().strip())
print("--- cluster console"); print(clu.console().strip())

frames = [f for f in bus.frames() if not f["err"]]
ts = [f["t_ms"] for f in frames if f["id"] == 0x0B4]
gap = max(b - a for a, b in zip(ts, ts[1:]))

print("--- longest silence of the speed frame: %.0f ms" % gap)
print("--- %d frames in all, %d not acked" % (len(frames), sum(1 for f in frames if not f["acked"])))
