# test_service.py: service mode
#
# Copyright (c) 2026 Armstrong Subero
# SPDX-License-Identifier: Apache-2.0

import hashlib
import os
import re
import sys
from io import StringIO

S, P = sys.argv[1], sys.argv[2]
PREFIX = os.environ.get("ECU_PREFIX", "ecu")
HERE = os.path.dirname(os.path.abspath(__file__))

sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "fleet"))
sys.path.insert(0, os.path.join(HERE, "..", "panel"))

from canbus import Bus, provision
import panel_protocol as proto
from fleet_bridge import Bridge
import fleet_env as fe

fe.django(P)

gun, proxy = fe.start(P)

from django.core.management import call_command
from django.core.files.uploadedfile import SimpleUploadedFile
from fleet.models import Device, Release
from fleet.admin import ReleaseForm
import sign_release

Release.objects.all().delete()
Device.objects.all().delete()

results = []

def note(name, ok, got=""):
    results.append(bool(ok))
    print("%s  %s   %s" % ("PASS" if ok else "FAIL", name, got), flush=True)


bus = Bus(S + "/baoemu/python")


def setup(chip):
    for p in ("PB1", "PB2", "PB3", "PB11", "PB12"):
        chip.set_input(p, 1)

    chip.adc_set_mv(0, 800)


eng = bus.add(S + "/build/" + PREFIX + "_engine.elf", setup=setup)
clu = bus.add(S + "/build/" + PREFIX + "_cluster.elf")

provision(eng, clu)

text = bytearray()

br = Bridge(lambda d: eng.uart_send(d), lambda d: text.extend(d),
            clock=lambda: eng.cycles / 350e6)

eng.on_uart(lambda inst, b: br.feed(bytes([b])) if inst == 2 else None)


def send(data, gap_ms=20):
    for b in data:
        eng.uart_send(bytes([b]))
        bus.run_ms(gap_ms)


def last(ident):
    f = [f for f in bus.frames() if not f["err"] and f["id"] == ident]

    return f[-1] if f else None


def count(ident):
    return len([f for f in bus.frames() if not f["err"] and f["id"] == ident])


def alone_until(pattern, limit_ms=60000, start=None):
    start = len(text) if start is None else start
    done = 0

    while done < limit_ms:
        m = re.search(pattern, text[start:].decode("ascii", "replace"))

        if m:
            return m

        bus.run_alone(eng, 50)

        done += 50

    return None


def upload(version, size, damage=False):
    data = sign_release.pack(fe.release_key(), version, os.urandom(size))

    form = ReleaseForm(data={"published": True, "notes": ""},
                       files={"image": SimpleUploadedFile("r%d.baou" % version, data)})

    assert form.is_valid(), form.errors.as_text()

    form.save()

    if damage:
        r = Release.objects.get(version=version)
        b = bytearray(open(r.image.path, "rb").read())
        b[100] ^= 1

        open(r.image.path, "wb").write(b)

        r.sha256 = hashlib.sha256(b).hexdigest()

        r.save()

    return data


CHECK = r"check (-?\d+): offered (\d+), staged (\d+), heartbeat (-?\d+), ([^\r]*)"
VAULT = 0x603D9000

try:
    bus.run_ms(600)
    note("cluster in step before anything", "in step" in clu.console(), "")

    send(proto.speed(60) + proto.body(0))
    bus.run_ms(300)

    mark = len(text)

    send(proto.action(proto.SERVICE))
    bus.run_ms(300)

    f = last(0x0B4)

    note("service refused while driving at 60 km/h",
         b"service: refused" in text[mark:] and f and ((f["data"][5] << 8) | f["data"][6]) == 6000,
         f and f["data"].hex())

    send(proto.speed(0) + proto.body(proto.BODY_BRAKE))
    bus.run_ms(300)

    mark = len(text)

    send(proto.action(proto.SERVICE))
    bus.run_ms(200)
    note("service refused at 0 km/h without the parking brake", b"service: refused" in text[mark:], "")

    send(proto.body(proto.BODY_PARKING))
    bus.run_ms(300)

    mark = len(text)
    n_speed = count(0x0B4)

    send(proto.action(proto.SERVICE))
    bus.run_ms(500)

    st = last(0x3A0)

    note("parked: engine tells the cluster in the authenticated status frame",
         b"service: parked" in text[mark:] and st and st["data"][0] & 0x08, st and st["data"].hex())

    bus.run_ms(700)

    after = count(0x0B4)
    con = clu.console()

    note("cluster shows service mode while the engine is off the bus",
         "going to service mode" in con and "ENGINE IN SERVICE MODE" in con.splitlines()[-1],
         con.splitlines()[-1][:90])

    m = alone_until(r"serial ([0-9a-f]{16}), (not enrolled|enrolled)", start=mark)

    note("service boot: fleet client up, key made in the vault", m and m.group(2) == "not enrolled",
         m and m.group(0))

    serial = m.group(1)

    bus.run_alone(eng, 300)

    stopped = count(0x0B4)

    note("no vehicle frames from the engine in service mode", stopped == after, (n_speed, after, stopped))

    vault_before = bytes(eng.read(VAULT, 256))

    note("vault page holds a key record", any(vault_before), vault_before[:8].hex())

    mark = len(text)

    br.type("enroll AAAAAAAAAA\n")

    m = alone_until(r"enroll (-?\d+): ([^\r]*)", start=mark)

    note("unknown board cannot enroll", m and m.group(1) == "-4", m and m.group(0))

    out = StringIO()

    call_command("fleet_enroll", serial, stdout=out)

    mark = len(text)

    br.type("enroll %s\n" % out.getvalue().strip())

    m = alone_until(r"enroll (-?\d+): ([^\r]*)", start=mark)

    note("enrolled with the one time code", m and m.group(1) == "0", m and m.group(0))
    note("server has the board active", Device.objects.get(serial=serial).status == Device.ACTIVE, "")

    good = upload(2, 6000)
    mark = len(text)

    br.type("check\n")

    m = alone_until(CHECK, start=mark)

    note("signed release 2 staged", m and m.groups()[:4] == ("0", "2", "2", "0"), m and m.group(0))
    note("staged bytes are the signed release", bytes(eng.read(0x602C0000, len(good))) == good, len(good))

    upload(3, 5000, damage=True)

    mark = len(text)

    br.type("check\n")

    m = alone_until(CHECK, start=mark)

    note("tampered release 3 refused and not marked as staged",
         m and m.group(1) == "-7" and m.group(3) == "0"
         and bytes(eng.read(0x603C1000, 4)) != b"BFS1", m and m.group(0))

    good = upload(4, 7000)
    mark = len(text)

    br.type("check\n")

    m = alone_until(CHECK, start=mark)

    note("signed release 4 staged after that", m and m.groups()[:4] == ("0", "4", "4", "0")
         and bytes(eng.read(0x602C0000, len(good))) == good, m and m.group(0))

    d = Device.objects.get(serial=serial)
    d.status = Device.REVOKED

    d.save()

    mark = len(text)

    br.type("check\n")

    m = alone_until(CHECK, start=mark)

    note("revoked board refused by the server", m and m.group(1) == "-4", m and m.group(0))

    mark = len(text)

    br.type("exit\n")

    m = alone_until(r"fleet: ([^\r]*)", start=mark)

    note("engine restarts as the ECU and reports its fleet state",
         m and m.group(1) == "enrolled, update staged", m and m.group(0))

    bus.run_alone(eng, 1)
    bus.run_ms(900)

    con = clu.console()
    st = last(0x3A0)

    note("cluster back in step, status frame carries enrolled and staged",
         "status: engine enrolled, update staged" in con and st["data"][0] & 0x30 == 0x30
         and "in step" in con.splitlines()[-1], con.splitlines()[-1][:90])

    f = last(0x0B4)

    note("vehicle frames flow again", count(0x0B4) > stopped + 50, (stopped, count(0x0B4)))

    mark = len(text)

    send(proto.action(proto.STRAY_READ))
    bus.run_ms(900)

    note("stray read of the vault page with a key in it: page fault, key untouched",
         b"load page fault at 0x603d9000" in text[mark:] and bytes(eng.read(VAULT, 256)) == vault_before,
         "")

    note("cluster in step again after that restart", "in step" in clu.console().splitlines()[-1], "")
finally:
    gun.terminate()
    proxy.terminate()

print("--- engine console")
print(text.decode("ascii", "replace").strip())
print("--- cluster console")
print(clu.console().strip())

frames = [f for f in bus.frames() if not f["err"]]

print("--- %d frames, not acked: %s" % (len(frames), sorted(set("0x%03X" % f["id"] for f in frames if not f["acked"]))))
print("bridge frames %d, bad %d" % (br.frames, br.bad_frames))
print("%d passed, %d failed" % (sum(results), len(results) - sum(results)))
