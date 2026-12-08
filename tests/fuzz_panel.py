# fuzz_panel.py: fuzz of the engine's serial command reader
#
# Copyright (c) 2026 Armstrong Subero
# SPDX-License-Identifier: Apache-2.0

import os
import random
import sys

S = sys.argv[1]
SEED = int(sys.argv[2]) if len(sys.argv) > 2 else 1
PREFIX = os.environ.get("ECU_PREFIX", "ecu")

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "..", "panel"))

from canbus import Bus, provision

rnd = random.Random(SEED)
bus = Bus(S + "/baoemu/python")

def setup(chip):
    for p in ("PB1", "PB2", "PB3", "PB11", "PB12"):
        chip.set_input(p, 1)

    chip.adc_set_mv(0, 800)


eng = bus.add(S + "/build/" + PREFIX + "_engine.elf", setup=setup)
clu = bus.add(S + "/build/" + PREFIX + "_cluster.elf")

provision(eng, clu)
bus.run_ms(400)

def value_frame():
    """A whole rpm or odometer frame with a good check byte and any value."""

    if rnd.randrange(2):
        body = [0xF1, rnd.randrange(256), rnd.randrange(256)]
    else:
        body = [0xF2, rnd.randrange(256), rnd.randrange(256), rnd.randrange(256)]

    check = 0xFF

    for x in body:
        check ^= x

    return bytes(body + [check])


prev = 0
sent = 0
whole = 0

for ms in range(1600):
    if ms % 20 == 7:
        eng.uart_send(value_frame())

        whole += 1
        prev = 0

        bus.run_ms(1)

        continue

    for _ in range(2):
        pick = rnd.randrange(10)

        if pick < 5:
            b = rnd.randrange(256)
        elif pick < 8:
            b = prev ^ 0xFF
        else:
            b = rnd.choice([0xF1, 0xF2, 0xE0, 0xF0, 0xA5, 0x00, 0xFF])

        if 0xE1 <= prev <= 0xE5 and b == prev ^ 0xFF:
            b ^= 0x10

        eng.uart_send(bytes([b]))

        prev = b
        sent += 1

    bus.run_ms(1)

bus.run_ms(400)

frames = [f for f in bus.frames() if not f["err"]]
speed = [f for f in frames if f["id"] == 0x0B4]
rpm = [f for f in frames if f["id"] == 0x1C4]
odo = [f for f in frames if f["id"] == 0x611]
gaps = [b["t_ms"] - a["t_ms"] for a, b in zip(speed, speed[1:])]
top_kmh = max(((f["data"][5] << 8) | f["data"][6]) / 100.0 for f in speed)
top_rpm = max(((f["data"][0] << 8) | f["data"][1]) * 0.78125 for f in rpm)
top_odo = max(int.from_bytes(f["data"][4:8], "big") for f in odo)
values = len(set(bytes(f["data"][5:7]) for f in speed))
rpms = len(set(bytes(f["data"][0:2]) for f in rpm))
odos = len(set(bytes(f["data"][4:8]) for f in odo))
econ, ccon = eng.console(), clu.console()

checks = [
    ("engine never left the bus: longest gap of the speed frame %.1f ms" % max(gaps), max(gaps) < 40),
    ("road speed never above 180 km/h: top %.2f" % top_kmh, top_kmh <= 180.0),
    ("engine speed never above 8000 rpm: top %.0f" % top_rpm, top_rpm <= 8000),
    ("odometer never above 999999 km: top %d" % top_odo, top_odo <= 999999 + 1),
    ("the fuzz did reach the reader: %d different speeds on the bus" % values, values > 5),
    ("no fault, no safe state, no restart", "MMU" not in econ and "SELF TEST" not in econ
     and econ.count("Bao ECU engine node") == 1 and "service" not in econ),
    ("cluster refused nothing and lost nothing", ccon.splitlines()[-1].endswith("refused 0 lost 0")),
    ("no frame with a bad CRC, every frame of the engine acknowledged",
     all(f["acked"] for f in frames if f["id"] != 0x3A2)
     and not [f for f in bus.frames() if f["err"]][:-1]),
    ("engine speed and mileage did change: %d and %d different values" % (rpms, odos),
     rpms > 5 and odos >= 2),
]

for name, ok in checks:
    print("%s  %s" % ("PASS" if ok else "FAIL", name))

print("cluster: " + ccon.splitlines()[-1])

print("seed %d, %d bytes, %d whole value frames, %d frames on the bus: %d passed, %d failed" % (
    SEED, sent, whole, len(frames), sum(ok for _, ok in checks), sum(not ok for _, ok in checks)))
