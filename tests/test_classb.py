# test_classb.py: class B self tests on the engine node
#
# Copyright (c) 2026 Armstrong Subero
# SPDX-License-Identifier: Apache-2.0

import os
import sys

S = sys.argv[1]
MODE = sys.argv[2]
PREFIX = os.environ.get("ECU_PREFIX", "ecu")

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "..", "panel"))

from canbus import Bus, provision

STACK_BOTTOM = 0x61029000   # _main_stack_bottom in bao1x_mmu_keyvault.ld
IMAGE_END = 0x60060300 + os.path.getsize(S + "/build/" + PREFIX + "_engine.bin")
VEHICLE = (0x0AA, 0x0B4, 0x1C4, 0x1D3, 0x610, 0x611, 0x620)
bus = Bus(S + "/baoemu/python")

def setup(chip):
    for p in ("PB1", "PB2", "PB3", "PB11", "PB12"):
        chip.set_input(p, 1)

    chip.adc_set_mv(0, 800)


def word(chip, name):
    return int.from_bytes(chip.read(chip.symbol(name), 4), "little")


def flip(chip, addr, bit=0):
    b = bytearray(chip.read(addr, 1))
    b[0] ^= 1 << bit

    chip.write(addr, bytes(b))


eng = bus.add(S + "/build/" + PREFIX + "_engine.elf", setup=setup)
clu = bus.add(S + "/build/" + PREFIX + "_cluster.elf")

provision(eng, clu)

if MODE == "normal":
    bus.run_ms(1700)
else:
    bus.run_ms(300)

    t_fault = max(f["t_ms"] for f in bus.frames())

    if MODE == "switch":
        eng.set_input("PB12", 0)
    elif MODE == "stack":
        flip(eng, STACK_BOTTOM)
    elif MODE == "state":
        flip(eng, eng.symbol("classb_s_inv") + 4)
    elif MODE == "program":
        flip(eng, IMAGE_END - 4)

    bus.run_ms(1700 if MODE == "program" else 400)

print("--- engine console"); print(eng.console().strip())
print("--- cluster console"); print(clu.console().strip())

frames = [f for f in bus.frames() if not f["err"]]

print("--- %d frames, %d not acked" % (len(frames), sum(1 for f in frames if not f["acked"])))

print("ram cycles %d, program cycles %d, clock %d ms per 10 RTC ticks, last fault 0x%x" % (
    word(eng, "classb_ram_cycles"), word(eng, "classb_flash_cycles"),
    word(eng, "classb_clock_last_ms"), word(eng, "classb_last_fault")))

if MODE != "normal":
    last_vehicle = max(f["t_ms"] for f in frames if f["id"] in VEHICLE)
    status = [f for f in frames if f["id"] == 0x3A0]

    print("fault at %.0f ms, last vehicle frame at %.0f ms, last status frame at %.0f ms" % (
        t_fault, last_vehicle, status[-1]["t_ms"]))

    print("last status frame: " + status[-1]["data"].hex())
