# test_can.py: the BIO CAN controller under collisions and errors
#
# Copyright (c) 2026 Armstrong Subero
# SPDX-License-Identifier: Apache-2.0

import os
import re
import sys

S = sys.argv[1]
MODE = sys.argv[2]

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "..", "panel"))

from canbus import Bus, BIT, STEP, crc15, frame_bits

bus = Bus(S + "/baoemu/python")

def low_id(chip):
    chip.set_input("PB1", 0)
    chip.set_input("PB2", 1)


def high_id(chip):
    chip.set_input("PB1", 1)
    chip.set_input("PB2", 1)


def listener(chip):
    chip.set_input("PB1", 1)
    chip.set_input("PB2", 0)


def last_line(chip):
    lines = [l for l in chip.console().strip().split("\n") if l.startswith("sent")]

    return lines[-1].strip() if lines else "(no status line)"


def dominant_runs(since_step):
    """Lengths, in bit times, of every dominant stretch after a step."""

    out = []
    tr = bus.trace

    for i in range(1, len(tr) - 1):
        if tr[i + 1][0] > since_step and tr[i][1] == 0:
            out.append((tr[i + 1][0] - tr[i][0]) * STEP / BIT)

    return out


if MODE == "clash":
    a = bus.add(S + "/build/can_stress.elf", setup=low_id)
    b = bus.add(S + "/build/can_stress.elf", setup=high_id)

    bus.run_ms(410)

    frames = bus.frames()
    good = [f for f in frames if not f["err"] and f["crc_ok"]]

    for ident in (0x100, 0x200):
        mine = [f for f in good if f["id"] == ident]
        nums = [int.from_bytes(f["data"], "big") for f in mine]
        skips = sum(1 for x, y in zip(nums, nums[1:]) if y != x + 1)

        print("0x%03X: %d frames on the bus, %d not acked, counter skips %d" % (
            ident, len(mine), sum(1 for f in mine if not f["acked"]), skips))

    print("not acked at ms:", [round(f["t_ms"], 2) for f in good if not f["acked"]])
    print("frames the monitor could not decode: %d" % sum(1 for f in frames if f["err"]))
    print("frames with a bad CRC: %d" % sum(1 for f in frames if not f["err"] and not f["crc_ok"]))
    print("node 0x100:", last_line(a))
    print("node 0x200:", last_line(b))

if MODE == "errors":
    a = bus.add(S + "/build/can_stress.elf", setup=low_id)
    b = bus.add(S + "/build/can_stress.elf", setup=listener)

    bus.run_ms(20.4)

    bits = frame_bits(0x321, bytes([1, 2, 3, 4]))
    bad = list(bits)
    bad[40] ^= 1
    mark = bus.steps

    bus.send_raw(bad)
    bus.run_ms(3)

    print("frame with one flipped bit: longest dominant stretch after it"
          " started %.1f bit times" % max(dominant_runs(mark)))

    f = [x for x in bus.frames() if not x["err"] and x["id"] == 0x100][-1]
    next_sof = f["t_ms"]

    while next_sof * 350000 / STEP <= bus.steps:
        next_sof += 1.0

    at = int(next_sof * 350000 / STEP) + (30 * BIT) // STEP - bus.steps
    since = bus.steps + at

    bus.force_dominant(at, 1)
    bus.run_ms(6)

    print("one bit of a frame held dominant: the dominant stretch around it"
          " lasted %.1f bit times" % max(dominant_runs(since)))

    bus.run_ms(190)

    frames = bus.frames()
    mine = [f for f in frames if not f["err"] and f["crc_ok"] and f["id"] == 0x100]

    print("0x100 on the bus: %d frames, %d not acked" % (
        len(mine), sum(1 for f in mine if not f["acked"])))

    print("sender:  ", last_line(a))
    print("listener:", last_line(b))
