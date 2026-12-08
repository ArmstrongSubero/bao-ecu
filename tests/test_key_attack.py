# test_key_attack.py: attacks on the pairing and the key agreement
#
# Copyright (c) 2026 Armstrong Subero
# SPDX-License-Identifier: Apache-2.0

import os
import sys

from cryptography.hazmat.primitives.asymmetric import ec

S = sys.argv[1]
PREFIX = os.environ.get("ECU_PREFIX", "ecu")

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "..", "panel"))

from canbus import Bus, provision, session_key, key_messages, key_segments, PAIR_BASE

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

provision(eng, clu)


def inject(ident, kind, payload):
    for seg in key_segments(kind, payload):
        bus.send(ident, seg)


def last_line(chip):
    return chip.console().strip().splitlines()[-1]


def still_fine(what):
    bus.run_ms(250)

    ok = (session_key(eng) == key and session_key(clu) == key
          and "128 km/h 5290 rpm 48213 km" in last_line(clu) and "in step" in last_line(clu))

    note(what + ": both keep the key, cluster in step with the engine's values", ok, last_line(clu)[:60])


bus.run_ms(700)

key = session_key(eng)

note("start: provisioned boards agreed a key and are in step", key and key == session_key(clu)
     and "in step" in last_line(clu), key and key.hex())

first = key_messages(bus.frames(), 0x3A4)
hello = [m[1] for m in first if m[0] == 2][0]
fin = [m[1] for m in first if m[0] == 4][0]
pairs_before = (bytes(eng.read(PAIR_BASE, 72)), bytes(clu.read(PAIR_BASE, 72)))

# 1. The recorded exchange, played again to the cluster.
bus.run_ms(500)
inject(0x3A4, 2, hello)
bus.run_ms(250)

resp = [m for m in key_messages(bus.frames(), 0x3A5) if m[0] == 3]

inject(0x3A4, 4, fin)
bus.run_ms(200)

note("replayed HELLO and FIN: the cluster answered with a fresh key of its own and refused the old FIN",
     len(resp) == 2 and resp[0][1][:32] != resp[1][1][:32]
     and "key: REFUSED, signature is not the paired engine's" in clu.console(), "")

still_fine("after the replay")

# 2. A made up cluster asks the engine for a key.
bus.run_ms(800)

n = eng.console().count("key: REFUSED")

inject(0x3A5, 2, os.urandom(32))
bus.run_ms(250)
inject(0x3A5, 4, os.urandom(64))
bus.run_ms(200)
note("made up HELLO and FIN to the engine: refused", eng.console().count("key: REFUSED") == n + 1, "")
still_fine("after the made up cluster")

# 3. A made up engine: HELLO, then a FIN signed with a key of the attacker's own.
bus.run_ms(800)

n = clu.console().count("key: REFUSED, signature")

inject(0x3A4, 2, os.urandom(32))
bus.run_ms(250)
inject(0x3A4, 4, os.urandom(64))
bus.run_ms(200)
note("made up HELLO and FIN to the cluster: refused", clu.console().count("key: REFUSED, signature") == n + 1, "")
still_fine("after the made up engine")

# 4. A HELLO with a point of low order, which would make the shared secret zero.
bus.run_ms(800)
inject(0x3A4, 2, bytes(32))
bus.run_ms(250)
inject(0x3A4, 4, os.urandom(64))
bus.run_ms(200)
still_fine("after a HELLO of all zeros")

# 5. Another engine tries to pair with the paired cluster, and a cluster with the engine.
rogue = ec.generate_private_key(ec.SECP256R1()).public_key().public_numbers()
rogue_pub = rogue.x.to_bytes(32, "big") + rogue.y.to_bytes(32, "big")

inject(0x3A4, 1, rogue_pub)
inject(0x3A5, 1, rogue_pub)
bus.run_ms(300)

note("pairing by a stranger: the cluster refused, and neither pairing record changed",
     "key: REFUSED pairing" in clu.console()
     and (bytes(eng.read(PAIR_BASE, 72)), bytes(clu.read(PAIR_BASE, 72))) == pairs_before, "")

still_fine("after the stranger's pairing")

# 6. An unpair message with a made up MAC.
n = clu.console().count("key: REFUSED, signature")

inject(0x3A4, 5, os.urandom(7))
bus.run_ms(200)

note("made up unpair message: refused, the cluster is still paired",
     clu.console().count("key: REFUSED, signature") == n + 1
     and bytes(clu.read(PAIR_BASE, 72)) == pairs_before[1], "")

still_fine("after the made up unpair")

print("--- engine console"); print(eng.console().strip())
print("--- cluster console"); print(clu.console().strip())

frames = [f for f in bus.frames() if not f["err"]]

print("--- %d frames" % len(frames))
print("%d passed, %d failed" % (sum(results), len(results) - sum(results)))
