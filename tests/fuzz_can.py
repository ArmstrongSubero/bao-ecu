# fuzz_can.py: fuzz of the bus
#
# Copyright (c) 2026 Armstrong Subero
# SPDX-License-Identifier: Apache-2.0

import os
import random
import re
import sys

S = sys.argv[1]
SEED = int(sys.argv[2]) if len(sys.argv) > 2 else 1
PREFIX = os.environ.get("ECU_PREFIX", "ecu")

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "..", "panel"))

from canbus import Bus, provision

rnd = random.Random(SEED)
OWN = [0x0AA, 0x0B4, 0x1C4, 0x1D3, 0x610, 0x611, 0x620, 0x3A0, 0x3A1, 0x3A2, 0x3A3, 0x3A4, 0x3A5]
bus = Bus(S + "/baoemu/python")

def setup(chip):
    for p in ("PB1", "PB2", "PB3", "PB11", "PB12"):
        chip.set_input(p, 1)

    chip.adc_set_mv(0, 800)


eng = bus.add(S + "/build/" + PREFIX + "_engine.elf", setup=setup)
clu = bus.add(S + "/build/" + PREFIX + "_cluster.elf")

provision(eng, clu)
bus.run_ms(600)

before = len(clu.console())

sent = 0

for burst in range(300):
    for _ in range(rnd.randrange(1, 4)):
        ident = rnd.choice(OWN) if rnd.randrange(10) < 4 else rnd.randrange(0x800)
        data = bytes(rnd.randrange(256) for _ in range(rnd.randrange(0, 9)))

        bus.send(ident, data)

        sent += 1

    bus.run_ms(rnd.choice([2, 5, 9, 14]))

during = clu.console()[before:]

bus.run_ms(900)

econ, ccon = eng.console(), clu.console()
lines = re.findall(r"(\d+) km/h (\d+) rpm (\d+) km door (\d) brake (\d) lamp (\d) ([A-Za-z ]+) \|", during)
shown = sorted(set(l[:6] for l in lines))
truth = ("128", "5290", "48213", "0", "0", "0")
frames = [f for f in bus.frames() if not f["err"]]
ours = [f for f in frames if f["id"] == 0x0B4 and f["data"][5:7] == bytes([0x32, 0x1F])]

checks = [
    ("status lines during the noise: %d, every one shows only the engine's values" % len(lines),
     len(lines) >= 3 and shown == [truth]),
    ("cluster refused frames: %s" % re.search(r"refused (\d+)", ccon.splitlines()[-1]).group(1),
     int(re.search(r"refused (\d+)", ccon.splitlines()[-1]).group(1)) > 0),
    ("cluster in step again after the noise", ccon.splitlines()[-1].split("|")[0].strip().endswith("in step")),
    ("no fault and no restart on either node", "MMU" not in econ and "MMU" not in ccon
     and econ.count("Bao ECU engine node") == 1 and ccon.count("Bao ECU cluster node") == 1
     and "SELF TEST" not in econ),
    ("engine kept sending: %d of its speed frames on the bus" % len(ours), len(ours) > 250),
]

for name, ok in checks:
    print("%s  %s" % ("PASS" if ok else "FAIL", name))

print("engine:  " + econ.splitlines()[-1])
print("cluster: " + ccon.splitlines()[-1])

print("seed %d, %d random frames queued: %d passed, %d failed" % (
    SEED, sent, sum(ok for _, ok in checks), sum(not ok for _, ok in checks)))
