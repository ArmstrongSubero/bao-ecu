# test_ecu.py: engine node, cluster node and an attacker on one emulated CAN
# bus
#
# Copyright (c) 2026 Armstrong Subero
# SPDX-License-Identifier: Apache-2.0

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "..", "panel"))

from canbus import Bus, show, provision, session_key
from cryptography.hazmat.primitives.cmac import CMAC
from cryptography.hazmat.primitives.ciphers import algorithms

S = sys.argv[1]
PREFIX = os.environ.get("ECU_PREFIX", "ecu")
TRIP_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "ecu_engine.rram")

if os.path.exists(TRIP_FILE):
    os.remove(TRIP_FILE)

KEYS = []   # every key the two nodes agreed in this run, read from the engine's RAM

def note_key():
    k = session_key(eng)

    if k and k not in KEYS:
        KEYS.append(k)


def mac4(data3, fresh):
    out = []

    for key in KEYS:
        c = CMAC(algorithms.AES(key))

        c.update(bytes([0x03, 0xA0]) + bytes(data3) + fresh.to_bytes(4, "big"))
        out.append(c.finalize()[:4])

    return out


def sync_mac4(counter4, nonce4):
    out = []

    for key in KEYS:
        c = CMAC(algorithms.AES(key))

        c.update(bytes([0x03, 0xA1]) + bytes(counter4) + bytes(nonce4))
        out.append(c.finalize()[:4])

    return out


def good(ident):
    return [f for f in bus.frames() if not f["err"] and f["id"] == ident]


bus = Bus(S + "/baoemu/python")
eng = bus.add(S + "/build/" + PREFIX + "_engine.elf")
clu = bus.add(S + "/build/" + PREFIX + "_cluster.elf")

provision(eng, clu)

for p in ("PB1", "PB2", "PB3"):
    eng.set_input(p, 1)

eng.adc_set_mv(0, 400)

bus.run_ms(230)
eng.set_input("PB3", 0)          # real fault: the engine node reports it
eng.adc_set_mv(0, 800)
bus.run_ms(200)
eng.set_input("PB3", 1)          # fault cleared
bus.run_ms(150)

seen = [f for f in bus.frames() if not f["err"] and f["id"] == 0x3A0]
old = next(f for f in seen if f["data"][0] & 1)

print("attacker: forged frame with a made up MAC")
bus.send(0x3A0, bytes([0x01, 130, 4, (seen[-1]["data"][3] + 1) & 0xFF, 0xDE, 0xAD, 0xBE, 0xEF]))
bus.run_ms(30)
print("attacker: replay of a frame recorded at %.1f ms" % old["t_ms"])
bus.send(0x3A0, old["data"])
bus.run_ms(120)

print("--- engine console"); print(eng.console().strip())
print("--- cluster console"); print(clu.console().strip())

first_part = len([f for f in bus.frames() if not f["err"]])

note_key()
print("power cycle of the cluster, with a replay of an old sync frame")

old_sync = good(0x3A1)[1]
clu = bus.restart(clu, S + "/build/" + PREFIX + "_cluster.elf")
asks = len(good(0x3A2))

for _ in range(100):
    bus.run_ms(2)

    if len(good(0x3A2)) > asks:
        break

bus.send(0x3A1, old_sync["data"])
bus.run_ms(200)
print("--- cluster console after its power cycle"); print(clu.console().strip())

note_key()
print("power cycle of the engine")

eng = bus.restart(eng, S + "/build/" + PREFIX + "_engine.elf", rram=TRIP_FILE)

for p in ("PB1", "PB2", "PB3"):
    eng.set_input(p, 1)

eng.adc_set_mv(0, 800)

before = len(clu.console())

bus.run_ms(300)
print("--- engine console after its power cycle"); print(eng.console().strip())
print("--- cluster console since then"); print(clu.console()[before:].strip())

note_key()

every = [f for f in bus.frames() if not f["err"]]
frames = every[:first_part]

if os.environ.get("ECU_DUMP"):
    with open(os.environ["ECU_DUMP"], "w") as out:
        for f in every:
            out.write("%03X %s\n" % (f["id"], bytes(f["data"]).hex()))

ids = {}

for f in frames:
    ids.setdefault(f["id"], []).append(f)

print("--- whole run: %d frames, %d with a bad CRC, %d not acked" % (
    len(every), sum(1 for f in every if not f["crc_ok"]),
    sum(1 for f in every if not f["acked"])))

print("--- before the power cycles: %d frames, %d with a bad CRC, %d not acked" % (
    len(frames), sum(1 for f in frames if not f["crc_ok"]),
    sum(1 for f in frames if not f["acked"])))

for i in sorted(ids):
    ts = [f["t_ms"] for f in ids[i]]
    gap = (ts[-1] - ts[0]) / (len(ts) - 1) if len(ts) > 1 else 0

    print("  0x%03X  %4d frames, about every %.1f ms, last %s" % (
        i, len(ts), gap, ids[i][-1]["data"].hex(" ").upper()))

def near(got, want, slack):
    return abs(got - want) <= slack


# the pot is at 400 mV for 230 ms, then 800 mV: (mv - 300) * 180 / 700 km/h
for mv, pick in ((400, 5), (800, -1)):
    want = (mv - 300) * 180.0 / 700.0
    d = ids[0x0B4][pick]["data"]
    kmh = ((d[5] << 8) | d[6]) / 100.0
    r = ids[0x1C4][pick]["data"]
    rpm = ((r[0] << 8) | r[1]) * 25 / 32.0
    ok = near(kmh, want, 1.5) and near(rpm, 800 + kmh * 35, 2)

    print("--- pot %d mV: %.2f km/h (want %.2f), %.0f rpm: %s" % (
        mv, kmh, want, rpm, "ok" if ok else "WRONG"))

w = ids[0x0AA][-1]["data"]
wheel = (((w[0] & 0x7F) << 8) | w[1]) * 0.01 - 67.67
ui = ids[0x610][-1]["data"][2]

print("--- wheel speed frame %.2f km/h, dash speed frame %d km/h: %s" % (
    wheel, ui, "ok" if near(wheel, 128.57, 1.5) and near(ui, 128, 1.5) else "WRONG"))

ts = [f["t_ms"] for f in ids[0x0B4]]
gaps = sorted(b - a for a, b in zip(ts, ts[1:]))

print("--- SPEED frame gaps: shortest %.3f, middle %.3f, longest %.3f ms: %s" % (
    gaps[0], gaps[len(gaps) // 2], gaps[-1],
    "ok" if near(gaps[len(gaps) // 2], 10.0, 0.05) else "WRONG"))

for f in every:
    if not f["acked"]:
        print("--- not acked: 0x%03X at %.2f ms" % (f["id"], f["t_ms"]))

kms = [int.from_bytes(f["data"][4:8], "big") for f in ids[0x611]]

print("--- odometer frames: %s km" % kms)

if len(sys.argv) > 2:
    want = int(sys.argv[2])

    print("--- odometer rolled over to %d km: %s" % (
        want, "ok" if kms[0] == want - 1 and kms[-1] == want else "WRONG"))

fresh, ok, bad, sync_ok, sync_bad, nonce = 0, 0, 0, 0, 0, None

for f in every:
    d = f["data"]

    if f["id"] == 0x3A2:
        nonce = d[:4]
    elif f["id"] == 0x3A1:
        if nonce is not None and bytes(d[4:8]) in sync_mac4(d[:4], nonce):
            fresh, sync_ok = int.from_bytes(d[:4], "big"), sync_ok + 1
        else:
            sync_bad += 1
    elif f["id"] == 0x3A0:
        cand = (fresh & ~0xFF) | d[3]

        if cand <= fresh:
            cand += 256

        if bytes(d[4:8]) in mac4(d[:3], cand):
            fresh, ok = cand, ok + 1
        else:
            bad += 1

            print("--- host: status frame at %.1f ms does not check (%s)" % (f["t_ms"], d.hex(" ")))

print("--- host check with its own AES CMAC: status %d good, %d bad; sync %d good, %d bad" % (
    ok, bad, sync_ok, sync_bad))
