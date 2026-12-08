# test_key_return.py: the engine comes back after a long absence
#
# Copyright (c) 2026 Armstrong Subero
# SPDX-License-Identifier: Apache-2.0

import os
import re
import sys
import tempfile

S = sys.argv[1]
PREFIX = os.environ.get("ECU_PREFIX", "ecu")

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "..", "panel"))

from canbus import Bus, provision, session_key, key_messages

def setup(chip):
    for p in ("PB1", "PB2", "PB3", "PB11", "PB12"):
        chip.set_input(p, 1)

    chip.adc_set_mv(0, 800)


ELF = S + "/build/" + PREFIX + "_engine.elf"
bus = Bus(S + "/baoemu/python")
eng = bus.add(ELF, setup=setup)
clu = bus.add(S + "/build/" + PREFIX + "_cluster.elf")

provision(eng, clu)
bus.run_ms(700)

first = session_key(clu)

rram = os.path.join(tempfile.mkdtemp(), "engine.rram")

eng.rram_save(rram)

bus.nodes = [n for n in bus.nodes if n["chip"] is not eng]

eng.close()
bus.run_ms(3000)

asked = len([m for m in key_messages(bus.frames(), 0x3A5) if m[0] == 2])
alone = clu.console()

eng = bus.add(ELF, rram=rram, setup=setup)
t_back = bus.steps
before = len(bus.frames())

bus.run_ms(900)

new = [f for f in bus.frames()[before:] if not f["err"]]
t0 = min(f["t_ms"] for f in new)
status = [f["t_ms"] for f in new if f["id"] == 0x3A0]
econ, ccon = eng.console(), clu.console()
since = ccon[len(alone):]
last = [l for l in ccon.strip().splitlines() if " | frames " in l][-1]

checks = [
    ("start: key agreed and in step", first is not None and "in step" in alone),
    ("engine gone for 3 s: the cluster noticed and kept trying",
     "status lost" in alone and (asked >= 1 or "NO STATUS" in alone)),
    ("engine back: one key agreed, not two",
     econ.count("key: agreed") == 1 and since.count("key: agreed") == 1),
    ("the new key is the same on both and differs from the old one",
     session_key(eng) is not None and session_key(eng) == session_key(clu) and session_key(eng) != first),
    ("first status frame %.0f ms after the engine's first frame" % (status[0] - t0 if status else -1),
     bool(status) and status[0] - t0 < 400),
    ("no exchange failed on either side", "exchange failed" not in econ and "exchange failed" not in since),
    ("cluster in step at the new trip", "in step" in last),
]

for name, ok in checks:
    print("%s  %s" % ("PASS" if ok else "FAIL", name))

print("--- engine console"); print(econ.strip())
print("--- cluster console"); print(ccon.strip())

for ident in (0x3A4, 0x3A5):
    print("0x%03X messages: %s" % (ident, [(k, round(t)) for k, _, t in key_messages(bus.frames(), ident)]))

print("%d passed, %d failed" % (sum(ok for _, ok in checks), sum(not ok for _, ok in checks)))
