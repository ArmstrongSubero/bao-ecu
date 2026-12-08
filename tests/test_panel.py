# test_panel.py: the PC panel's commands on the engine node's serial line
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

from canbus import Bus, provision
import panel_protocol as proto

bus = Bus(S + "/baoemu/python")

def setup(chip):
    for p in ("PB1", "PB2", "PB3", "PB11", "PB12"):
        chip.set_input(p, 1)

    chip.adc_set_mv(0, 800)


eng = bus.add(S + "/build/" + PREFIX + "_engine.elf", setup=setup)
clu = bus.add(S + "/build/" + PREFIX + "_cluster.elf")

provision(eng, clu)


def send(data, gap_ms=20):
    for b in data:
        eng.uart_send(bytes([b]))
        bus.run_ms(gap_ms)


def last(ident):
    f = [f for f in bus.frames() if not f["err"] and f["id"] == ident]

    return f[-1]["data"] if f else None


def report(what):
    spd = last(0x0B4)
    kmh = ((spd[5] << 8) | spd[6]) / 100.0
    body = last(0x620)
    brake = last(0x1D3)
    status = last(0x3A0)

    print("%-34s speed %6.2f km/h, 0x620 %s, 0x1D3 %s, status %s" % (
        what, kmh, body.hex(), brake.hex(), status[:3].hex()))


def refresh():
    send(proto.speed(60) + proto.doors(proto.DOOR_FR)
         + proto.body(proto.BODY_BRAKE | proto.BODY_PARKING))


def values():
    rpm = last(0x1C4)
    odo = last(0x611)
    spd = last(0x0B4)

    return "speed %.0f km/h, %.0f rpm (running %d), odometer %d km" % (
        ((spd[5] << 8) | spd[6]) / 100.0,
        ((rpm[0] << 8) | rpm[1]) * 0.78125, (rpm[3] >> 3) & 1,
        int.from_bytes(odo[4:8], "big"))


if len(sys.argv) > 2 and sys.argv[2] == "values":
    bus.run_ms(600)
    print("%-40s %s" % ("pot at 800 mV, no panel", values()))
    send(proto.speed(60) + proto.rpm(3000) + proto.odometer(123456))
    bus.run_ms(700)
    print("%-40s %s" % ("panel: 60, 3000 rpm, 123456 km", values()))

    bad = bytearray(proto.rpm(6000)); bad[3] ^= 1

    send(bytes(bad) + proto.speed(60))
    send(proto.odometer(777)[:3])
    bus.run_ms(150)
    send(proto.odometer(777)[3:] + proto.speed(60))
    send(bytes([0xF1, 0xFF, 0xFF, 0xF1]) + proto.speed(60))
    bus.run_ms(700)
    print("%-40s %s" % ("bad check, late bytes, 65535 rpm", values()))
    send(proto.rpm(0) + proto.speed(180) + proto.odometer(999999))
    bus.run_ms(700)
    print("%-40s %s" % ("panel: 180, 0 rpm, 999999 km", values()))
    send(proto.rpm_auto() + proto.odometer(99))
    bus.run_ms(1200)
    print("%-40s %s" % ("panel: rpm follows speed, 99 km", values()))
    send(proto.action(proto.LOCAL))
    bus.run_ms(600)
    print("%-40s %s" % ("back to the pot and the switches", values()))
    print("--- cluster console"); print(clu.console().strip())

    frames = [f for f in bus.frames() if not f["err"]]

    print("--- %d frames, %d not acked" % (len(frames), sum(1 for f in frames if not f["acked"])))
    sys.exit(0)

if len(sys.argv) > 2 and sys.argv[2] == "state":
    bus.run_ms(500)
    report("pot at 800 mV, no panel")
    send(proto.action(proto.STATE_BIT))
    bus.run_ms(300)
    report("after the flipped state bit")
    send(proto.action(proto.RESTART))
    bus.run_ms(900)
    report("after the restart command")
    print("--- engine console"); print(eng.console().strip())
    print("--- cluster console"); print(clu.console().strip())

    frames = [f for f in bus.frames() if not f["err"]]

    print("--- %d frames, %d not acked" % (len(frames), sum(1 for f in frames if not f["acked"])))
    sys.exit(0)

bus.run_ms(600)
report("pot at 800 mV, no panel")

refresh()
bus.run_ms(600)
report("panel: 60, door FR, brake, parking")

send(bytes([proto.STACK_CANARY]))
bus.run_ms(150)
send(bytes([proto.STACK_CANARY ^ 0xFF]))
send(bytes([proto.STRAY_READ, proto.STRAY_READ, 0x00, 0xFF, 0xB6, 0x49]))
bus.run_ms(600)
report("noise: late pair, repeat, 00 FF, B6 49")

send(proto.speed(0) + proto.speed(180) + proto.doors(0x0F)
     + proto.body(proto.BODY_SEATBELT | proto.BODY_CHECK))

bus.run_ms(600)
report("panel: 180, all doors, belt, check")

send(proto.action(proto.STRAY_READ))
bus.run_ms(900)
report("after the stray read and restart")
refresh()
bus.run_ms(600)
report("panel sends its state again")

send(proto.action(proto.STACK_CANARY))
bus.run_ms(300)
report("after the failed self test")
send(proto.action(proto.RESTART))
bus.run_ms(1000)
report("after the restart command")

refresh()
send(proto.action(proto.LOCAL))
bus.run_ms(600)
report("back to the pot and the switches")

print("--- engine console"); print(eng.console().strip())
print("--- cluster console"); print(clu.console().strip())

frames = [f for f in bus.frames() if not f["err"]]

print("--- %d frames, %d not acked" % (len(frames), sum(1 for f in frames if not f["acked"])))
