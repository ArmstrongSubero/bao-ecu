# test_key_jumper.py: the cluster's unpair jumper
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

from canbus import Bus, provision, session_key, PAIR_BASE

def setup(chip):
    for p in ("PB1", "PB2", "PB3", "PB11", "PB12"):
        chip.set_input(p, 1)

    chip.adc_set_mv(0, 800)


bus = Bus(S + "/baoemu/python")
eng = bus.add(S + "/build/" + PREFIX + "_engine.elf", setup=setup)
clu = bus.add(S + "/build/" + PREFIX + "_cluster.elf", setup=lambda c: c.set_input("PB12", 0))

provision(eng, clu)
bus.run_ms(500)

con = clu.console()

checks = [
    ("cluster with the jumper on: pairing record erased at power up",
     "not paired" in con and not any(clu.read(PAIR_BASE, 72))),
    ("no key on either side, the engine keeps asking",
     session_key(eng) is None and session_key(clu) is None and "no key yet" in eng.console()),
    ("no status frame on the bus", not [f for f in bus.frames() if not f["err"] and f["id"] == 0x3A0]),
]

for name, ok in checks:
    print("%s  %s" % ("PASS" if ok else "FAIL", name))

print("--- cluster console"); print(con.strip())
print("%d passed, %d failed" % (sum(ok for _, ok in checks), sum(not ok for _, ok in checks)))
