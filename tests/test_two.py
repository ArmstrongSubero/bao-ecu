# test_two.py: two nodes sending at once on the emulated bus
#
# Copyright (c) 2026 Armstrong Subero
# SPDX-License-Identifier: Apache-2.0

import sys
from canbus import Bus, show

S = sys.argv[1]
bus = Bus(S + "/baoemu/python")
a = bus.add(S + "/build/can_demo.elf")
b = bus.add(S + "/build/can_listen.elf")

bus.run_ms(12)
bus.send(0x123, bytes([0xDE, 0xAD, 0xBE, 0xEF, 0x01]))
bus.run_ms(3)
print("--- node A console"); print(a.console().strip())
print("--- node B console"); print(b.console().strip())
print("--- bus monitor"); show(bus.frames())
