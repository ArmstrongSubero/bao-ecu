# fuzz_key.py: fuzz of the key manager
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

from canbus import Bus, provision, session_key, key_segments, PAIR_BASE

rnd = random.Random(SEED)
SIZES = {1: 64, 2: 32, 3: 96, 4: 64, 5: 7}

def blob(n):
    return bytes(rnd.randrange(256) for _ in range(n))


def setup(chip):
    for p in ("PB1", "PB2", "PB3", "PB11", "PB12"):
        chip.set_input(p, 1)

    chip.adc_set_mv(0, 800)


bus = Bus(S + "/baoemu/python")
eng = bus.add(S + "/build/" + PREFIX + "_engine.elf", setup=setup)
clu = bus.add(S + "/build/" + PREFIX + "_cluster.elf")

provision(eng, clu)
bus.run_ms(700)

key = session_key(eng)
pairs = (bytes(eng.read(PAIR_BASE, 72)), bytes(clu.read(PAIR_BASE, 72)))
start_ok = key is not None and key == session_key(clu)
before = len(clu.console())
t0 = max(f["t_ms"] for f in bus.frames())

frames = 0
whole = 0

for burst in range(110):
    ident = rnd.choice([0x3A4, 0x3A5])
    pick = rnd.randrange(6)

    if pick == 0:
        bus.send(ident, blob(8))

        frames += 1
    elif pick == 1:
        kind = rnd.choice(list(SIZES))

        bus.send(ident, bytes([(kind << 5) | rnd.randrange(32)]) + blob(7))

        frames += 1
    else:
        kind = rnd.choice([1, 2, 2, 3, 4, 4, 5])
        body = blob(SIZES[kind])

        if kind == 2 and rnd.randrange(4) == 0:
            body = rnd.choice([bytes(32), b"\x01" + bytes(31), b"\xff" * 32])

        segs = key_segments(kind, body)

        if rnd.randrange(5) == 0:
            segs = segs[:rnd.randrange(1, len(segs) + 1)]

        if rnd.randrange(7) == 0:
            rnd.shuffle(segs)

        for s in segs:
            bus.send(ident, s)

        frames += len(segs)
        whole += 1

    bus.run_ms(rnd.choice([6, 12, 20, 35]))

bus.run_ms(600)

econ, ccon = eng.console(), clu.console()
during = ccon[before:]
lines = re.findall(r"(\d+) km/h (\d+) rpm (\d+) km door (\d) brake (\d) lamp (\d) ([A-Za-z ]+) \|", during)
good = [f for f in bus.frames() if not f["err"]]
speed = [f for f in good if f["id"] == 0x0B4 and f["t_ms"] > t0]
gaps = [b["t_ms"] - a["t_ms"] for a, b in zip(speed, speed[1:])]
answers = len(re.findall(r"key: REFUSED", econ)) + len(re.findall(r"key: REFUSED", ccon))

checks = [
    ("start: the two boards agreed a key", start_ok),
    ("both still hold the key they started with", session_key(eng) == key and session_key(clu) == key),
    ("no new key was agreed", econ.count("key: agreed") == 1 and ccon.count("key: agreed") == 1),
    ("both pairing records unchanged", (bytes(eng.read(PAIR_BASE, 72)), bytes(clu.read(PAIR_BASE, 72))) == pairs),
    ("every status line of the cluster shows the engine's values, in step: %d lines" % len(lines),
     len(lines) >= 3 and all(l == ("128", "5290", "48213", "0", "0", "0", "in step") for l in lines)),
    ("the engine kept its beat: longest gap of the speed frame %.1f ms" % max(gaps), max(gaps) < 40),
    ("no fault and no restart on either node", "MMU" not in econ and "MMU" not in ccon
     and econ.count("Bao ECU engine node") == 1 and ccon.count("Bao ECU cluster node") == 1
     and "SELF TEST" not in econ),
    ("the made up exchanges that got as far as a signature were refused: %d" % answers, answers >= 1),
]

for name, ok in checks:
    print("%s  %s" % ("PASS" if ok else "FAIL", name))

print("engine:  " + econ.splitlines()[-1])
print("cluster: " + ccon.splitlines()[-1])

print("seed %d, %d made up frames, %d of them in whole messages or runs: %d passed, %d failed" % (
    SEED, frames, whole, sum(ok for _, ok in checks), sum(not ok for _, ok in checks)))
