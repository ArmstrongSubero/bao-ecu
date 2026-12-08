# test_forge.py: forged vehicle frames against the cluster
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

from canbus import Bus, STEP, provision

bus = Bus(S + "/baoemu/python")

def setup(chip):
    for p in ("PB1", "PB2", "PB3", "PB11", "PB12"):
        chip.set_input(p, 1)

    chip.adc_set_mv(0, 800)


def toyota(ident, data):
    body = bytearray(data)
    body[7] = (8 + (ident & 0xFF) + (ident >> 8) + sum(body[:7])) & 0xFF

    return bytes(body)


def lines():
    return [l.strip() for l in clu.console().strip().split("\n")]


def refused():
    return sum(1 for l in lines() if l.startswith("REFUSED vehicle"))


eng = bus.add(S + "/build/" + PREFIX + "_engine.elf", setup=setup)
clu = bus.add(S + "/build/" + PREFIX + "_cluster.elf")

provision(eng, clu)
bus.run_ms(700)
print("before:", [l for l in lines() if "km/h" in l][-1])

speed = toyota(0x0B4, bytes([0, 0, 0, 0, 0, 0x61, 0xA8, 0]))   # 250.00 km/h

print("attack 1: forty forged speed frames of 250 km/h, 3 ms apart")

for i in range(40):
    bus.send(0x0B4, speed, after_steps=int(i * 3 * 350000 / STEP))

bus.run_ms(600)
print("  refused so far: %d" % refused())
print("  ", [l for l in lines() if "km/h" in l][-1])

print("attack 2: a forged speed frame placed between the status frame and its MAC")

status = [f for f in bus.frames() if not f["err"] and f["id"] == 0x3A0][-1]
t_next = status["t_ms"]

while t_next * 350000 / STEP <= bus.steps + 2000:
    t_next += 100.0

before = refused()

bus.send(0x0B4, speed, after_steps=int((t_next + 0.05) * 350000 / STEP) - bus.steps)
bus.run_ms(400)
print("  refused by this one: %d" % (refused() - before))
print("  ", [l for l in lines() if "km/h" in l][-1])

print("attack 3: a forged odometer frame of 999999 km")

odo = bytes([0, 0, 0, 0]) + (999999).to_bytes(4, "big")
last_odo = [f for f in bus.frames() if not f["err"] and f["id"] == 0x611][-1]
t_next = last_odo["t_ms"]

while t_next * 350000 / STEP <= bus.steps + 2000:
    t_next += 500.0

before = refused()

bus.send(0x611, odo, after_steps=int((t_next + 5.0) * 350000 / STEP) - bus.steps)
bus.run_ms(1100)
print("  refused by this one: %d" % (refused() - before))
print("  ", [l for l in lines() if "km/h" in l][-1])

shown = [l for l in lines() if "km/h" in l]

print("status lines that showed 250 km/h: %d" % sum(1 for l in shown if l.startswith("250 ")))
print("status lines that showed 999999 km: %d" % sum(1 for l in shown if " 999999 km" in l))

forged = [f for f in bus.frames() if not f["err"] and f["id"] == 0x0B4 and f["data"][5:7] == bytes([0x61, 0xA8])]

print("forged speed frames that reached the bus: %d" % len(forged))
print("--- engine console, last line:", eng.console().strip().split("\n")[-1].strip())
print("--- cluster console, last lines"); print("\n".join(lines()[-6:]))

frames = [f for f in bus.frames() if not f["err"]]

print("--- %d frames, %d not acked" % (len(frames), sum(1 for f in frames if not f["acked"])))
