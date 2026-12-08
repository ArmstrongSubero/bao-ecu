# test_key.py: pairing and key agreement, from two blank boards
#
# Copyright (c) 2026 Armstrong Subero
# SPDX-License-Identifier: Apache-2.0

import os
import re
import sys

from cryptography.hazmat.primitives.ciphers import algorithms
from cryptography.hazmat.primitives.cmac import CMAC

S = sys.argv[1]
PREFIX = os.environ.get("ECU_PREFIX", "ecu")

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "..", "panel"))

from canbus import Bus, session_key, key_messages, PAIR_BASE
import panel_protocol as proto

results = []

def note(name, ok, got=""):
    results.append(bool(ok))
    print("%s  %s   %s" % ("PASS" if ok else "FAIL", name, got), flush=True)


def setup(chip):
    for p in ("PB1", "PB2", "PB3", "PB11", "PB12"):
        chip.set_input(p, 1)

    chip.adc_set_mv(0, 800)


bus = Bus(S + "/baoemu/python")
eng = bus.add(S + "/build/" + PREFIX + "_engine.elf", setup=setup)
clu = bus.add(S + "/build/" + PREFIX + "_cluster.elf")


def send(data):
    for b in data:
        eng.uart_send(bytes([b]))
        bus.run_ms(20)


def good(ident):
    return [f for f in bus.frames() if not f["err"] and f["id"] == ident]


def last_line(chip):
    """The newest status line, the one with the counts after a bar."""

    lines = [l for l in chip.console().strip().splitlines() if " | frames " in l]

    return lines[-1] if lines else chip.console().strip().splitlines()[-1]


def status_checks(key):
    """How many status frames on the bus carry a MAC made with this key."""

    n = 0

    for f in good(0x3A0):
        d = bytes(f["data"])

        for trip in range(1, 6):
            for high in range(0, 3):
                fresh = (trip << 16) | (high << 8) | d[3]
                c = CMAC(algorithms.AES(key))

                c.update(bytes([0x03, 0xA0]) + d[:3] + fresh.to_bytes(4, "big"))

                if c.finalize()[:4] == d[4:8]:
                    n += 1

    return n


bus.run_ms(400)

e, c = eng.console(), clu.console()

note("two blank boards: both say not paired", "trip 1, not paired" in e and "not paired" in c, "")
note("no status and no group frame without a key", not good(0x3A0) and not good(0x3A3), "")
note("vehicle frames flow all the same, for the tracker", len(good(0x0B4)) > 20, len(good(0x0B4)))

note("cluster shows nothing and says NOT PAIRED", "0 km/h 0 rpm 0 km" in last_line(clu)
     and "NOT PAIRED" in last_line(clu), last_line(clu)[:60])

send(proto.action(0xE6))
bus.run_ms(200)

note("pairing refused while driving", "key: refused, the car is not parked" in eng.console()
     and not good(0x3A4), "")

send(proto.speed(0) + proto.body(proto.BODY_PARKING))
send(proto.action(0xE6))
bus.run_ms(800)

e, c = eng.console(), clu.console()

note("parked: paired on command", "key: paired with the cluster" in e and "key: paired with the engine" in c, "")

note("key agreed on both sides", "key: agreed with the cluster, number 1" in e
     and "key: agreed with the engine, number 1" in c, "")

k1e, k1c = session_key(eng), session_key(clu)

note("both hold the same 16 bytes in RAM", k1e and k1e == k1c, k1e and k1e.hex())
note("cluster in step with that key", "in step" in last_line(clu), last_line(clu)[:70])
note("status frames on the bus carry a MAC made with it", status_checks(k1e) >= 3, status_checks(k1e))

pub_e = bytes(eng.read(eng.symbol("keym_own_pub"), 64))
pub_c = bytes(clu.read(clu.symbol("keym_own_pub"), 64))
sent_e = [m for m in key_messages(bus.frames(), 0x3A4) if m[0] == 1]
sent_c = [m for m in key_messages(bus.frames(), 0x3A5) if m[0] == 1]

note("what went over the bus for pairing was the two public keys", sent_e and sent_c
     and sent_e[0][1] == pub_e and sent_c[0][1] == pub_c, "")

note("each stored the other's public key", bytes(eng.read(PAIR_BASE + 4, 64)) == pub_c
     and bytes(clu.read(PAIR_BASE + 4, 64)) == pub_e, "")

wire = b"".join(bytes(f["data"]) for f in bus.frames() if not f["err"])
keymsg = b"".join(m[1] for i in (0x3A4, 0x3A5) for m in key_messages(bus.frames(), i))

note("the key itself was never on the bus", k1e not in wire and k1e not in keymsg
     and k1e[:8] not in keymsg, "")

send(proto.action(proto.LOCAL))
bus.run_ms(600)

note("driving again: the cluster shows the engine's values", "128 km/h 5290 rpm 48213 km" in last_line(clu),
     last_line(clu)[:60])

send(proto.action(proto.RESTART))
bus.run_ms(1100)

k2e, k2c = session_key(eng), session_key(clu)

note("engine restarted: a new key, the same on both", k2e and k2e == k2c and k2e != k1e, k2e and k2e.hex())

note("cluster counted its second key and is in step at trip 2",
     "key: agreed with the engine, number 2" in clu.console() and "trip 2" in clu.console()
     and "in step" in last_line(clu), last_line(clu)[:70])

clu = bus.restart(clu, S + "/build/" + PREFIX + "_cluster.elf")

bus.run_ms(900)

k3e, k3c = session_key(eng), session_key(clu)

note("cluster power cycled: still paired, a third key, the same on both",
     "paired with an engine" in clu.console() and k3e and k3e == k3c and k3e not in (k1e, k2e),
     k3e and k3e.hex())

note("cluster in step again", "in step" in last_line(clu), last_line(clu)[:70])

send(proto.action(0xE7))
bus.run_ms(200)

note("forgetting refused while driving", eng.console().count("key: refused, the car is not parked") == 2
     and session_key(eng) == k3e, "")

send(proto.speed(0) + proto.body(proto.BODY_PARKING))

n_status = len(good(0x3A0))

send(proto.action(0xE7))
bus.run_ms(900)

note("parked: the engine forgets, and tells the cluster with a MAC", "key: pairing forgotten" in eng.console()
     and "key: pairing forgotten" in clu.console(), "")

note("both pairing records are empty and both keys are gone",
     not any(eng.read(PAIR_BASE, 72)) and not any(clu.read(PAIR_BASE, 72))
     and session_key(eng) is None and session_key(clu) is None, "")

note("cluster says NOT PAIRED, status frames stopped", "NOT PAIRED" in last_line(clu)
     and len(good(0x3A0)) - n_status <= 2, len(good(0x3A0)) - n_status)

send(proto.action(0xE6))
bus.run_ms(900)

k4 = session_key(eng)

note("paired again on command, a fourth key, in step", k4 and k4 == session_key(clu)
     and k4 not in (k1e, k2e, k3e) and "in step" in last_line(clu), last_line(clu)[:70])

print("--- engine console"); print(eng.console().strip())
print("--- cluster console"); print(clu.console().strip())

frames = [f for f in bus.frames() if not f["err"]]

print("--- %d frames, not acked: %s" % (len(frames), sorted(set("0x%03X" % f["id"] for f in frames if not f["acked"]))))

for ident in (0x3A4, 0x3A5):
    print("0x%03X messages: %s" % (ident, [(k, round(t)) for k, _, t in key_messages(bus.frames(), ident)]))

print("%d passed, %d failed" % (sum(results), len(results) - sum(results)))
