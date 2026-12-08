# fuzz_service.py: fuzz of the engine node in service mode
#
# Copyright (c) 2026 Armstrong Subero
# SPDX-License-Identifier: Apache-2.0

import os
import random
import re
import struct
import sys

S = sys.argv[1]
SEED = int(sys.argv[2]) if len(sys.argv) > 2 else 1
PREFIX = os.environ.get("ECU_PREFIX", "ecu")

sys.path.insert(0, S + "/baoemu/python")

from baoemu import Bao

rnd = random.Random(SEED)
VAULT, CERT, STAGED, REQUEST = 0x603D9000, 0x603C0000, 0x603C1000, 0x603C9000
results = []

def note(name, ok, got=""):
    results.append(bool(ok))
    print("%s  %s   %s" % ("PASS" if ok else "FAIL", name, got), flush=True)


def frame(kind, payload=b"", good=True):
    n = len(payload)
    check = kind ^ (n & 0xFF) ^ (n >> 8)

    for b in payload:
        check ^= b

    if not good:
        check ^= rnd.randrange(1, 256)

    return bytes([0xA5, kind, n & 0xFF, n >> 8]) + payload + bytes([check])


class Hostile:
    def __init__(self, chip):
        self.chip = chip
        self.rx = bytearray()
        self.text = bytearray()
        self.mode = "honest"
        self.typed = bytearray()
        self.asked = 0
        self.sent = 0

        chip.on_uart(self.byte)

    def byte(self, inst, b):
        if inst != 2:
            return

        if not self.rx and b != 0xA5:
            self.text.append(b)

            return

        self.rx.append(b)

        if len(self.rx) >= 4:
            n = self.rx[2] | (self.rx[3] << 8)

            if len(self.rx) == 5 + n:
                kind, payload = self.rx[1], bytes(self.rx[4:4 + n])

                self.rx.clear()

                self.asked += 1
                out = self.answer(kind, payload)

                if out:
                    self.sent += len(out)

                    self.chip.uart_send(out)

    def answer(self, kind, payload):
        m = self.mode

        if m == "honest":
            if kind == 0x05:
                data = bytes(self.typed[:64])

                del self.typed[:64]

                return frame(0x85, data)

            return frame(kind | 0x80, b"\x02")

        if m == "garbage":
            if kind == 0x05 and self.asked % 3 == 0:
                return frame(0x85, b"")

            return bytes(rnd.randrange(256) for _ in range(rnd.randrange(0, 80)))

        if m == "badframes":
            pick = rnd.randrange(5)

            if kind == 0x05 and self.asked % 3 == 0:
                pick = 5

            if pick == 0:
                return frame(rnd.randrange(256), os.urandom(rnd.randrange(0, 40)))

            if pick == 1:
                return frame(kind | 0x80, os.urandom(rnd.randrange(0, 40)), good=False)

            if pick == 2:
                return bytes([0xA5, kind | 0x80, 0xFF, 0xFF]) + os.urandom(rnd.randrange(0, 60))

            if pick == 3:
                return frame(kind | 0x80, os.urandom(rnd.randrange(1025, 1040)))

            if pick == 4:
                return frame(kind | 0x80, os.urandom(1024))[:rnd.randrange(1, 900)]

            return frame(kind | 0x80, b"")

        if m == "inputs":
            if kind == 0x05:
                pick = rnd.randrange(5)

                if pick == 0:
                    line = bytes(rnd.randrange(256) for _ in range(rnd.randrange(1, 64)))
                elif pick == 1:
                    line = b"enroll " + bytes(rnd.choice(b"ABCDEFGHJKLMNPQRSTUVWXYZ23456789 %\x00\xff")
                                              for _ in range(rnd.randrange(0, 56)))
                elif pick == 2:
                    line = rnd.choice([b"en", b"e", b"c", b"ex", b"s", b"enroll", b"enroll ", b"x" * 63])

                    if line == b"ex":
                        line = b"e"
                else:
                    line = bytes(rnd.choice(b"abcdefghijklmnopqrstuvwxyz 0123456789")
                                 for _ in range(rnd.randrange(1, 63)))

                    if line[:2] == b"ex":
                        line = b"q" + line

                line = line.replace(b"x", b"y")

                return frame(0x85, line + rnd.choice([b"\n", b"\r", b"\r\n", b""]))

            return frame(kind | 0x80, b"\x02")

        if m == "tlsjunk":
            if kind == 0x05:
                data = bytes(self.typed[:64])

                del self.typed[:64]

                return frame(0x85, data)

            if kind in (0x01, 0x02, 0x04):
                return frame(kind | 0x80, b"\x00")

            if kind == 0x03:
                want = payload[0] | (payload[1] << 8) if len(payload) == 2 else 0
                pick = rnd.randrange(5)

                if pick == 0:
                    n = want + rnd.randrange(1, 9)
                elif pick == 1:
                    return frame(0x83, bytes([rnd.randrange(1, 256)]))
                else:
                    n = rnd.randrange(0, want + 1)

                junk = os.urandom(n)

                if pick == 2 and n >= 5:
                    junk = bytes([rnd.choice([0x14, 0x15, 0x16, 0x17]), 3, 3,
                                  rnd.randrange(256), rnd.randrange(256)]) + junk[5:]

                return frame(0x83, b"\x00" + junk[:1030])

        return b""


def boot():
    chip = Bao()

    chip.set_stop_on_exception(False)
    chip.set_uart_instant(True)
    chip.load(S + "/build/" + PREFIX + "_engine.elf")
    chip.write(REQUEST, struct.pack("<I", 0x31565253))

    return chip


def alive(chip, h, what):
    h.mode = "honest"

    h.typed.clear()
    chip.run_ms(3500)

    mark = len(h.text)
    h.typed += b"\nserial\n"

    for _ in range(80):
        chip.run_ms(100)

        m = re.search(rb"serial ([0-9a-f]{16}), not enrolled", bytes(h.text[mark:]))

        if m:
            break

    faults = re.findall(rb"MMU:[^\r]*|exception[^\r]*|SELF TEST[^\r]*", bytes(h.text))

    ok = (m is not None and not faults
          and bytes(chip.read(VAULT, 256)) == vault
          and bytes(chip.read(CERT, 8)) == cert and bytes(chip.read(STAGED, 12)) == staged)

    note(what, ok, "answers %d, bytes sent %d, faults %s" % (h.asked, h.sent, faults[:2]))

    h.asked = h.sent = 0


chip = boot()
h = Hostile(chip)

for _ in range(100):
    chip.run_ms(100)

    if b"not enrolled" in h.text:
        break

note("engine starts in service mode from the request word", b"service mode" in h.text
     and b"not enrolled" in h.text, bytes(h.text[-60:]))

vault = bytes(chip.read(VAULT, 256))
cert = bytes(chip.read(CERT, 8))
staged = bytes(chip.read(STAGED, 12))

note("request word cleared, so the next boot is the ECU", bytes(chip.read(REQUEST, 4)) == b"\x00" * 4, "")

SCALE = int(os.environ.get("FUZZ_SCALE", "4"))

for mode, ms in (("garbage", 100000 * SCALE), ("badframes", 100000 * SCALE), ("inputs", 75000 * SCALE)):
    h.mode = mode

    chip.run_ms(ms)
    alive(chip, h, "after %s for %d s of board time" % (mode, ms // 1000))

h.mode = "tlsjunk"

for i in range(40):
    mark = len(h.text)
    h.typed += b"enroll ABCDEFGHJK\n"

    for _ in range(400):
        chip.run_ms(100)

        if re.search(rb"enroll (-?\d+):", bytes(h.text[mark:])):
            break

got = re.findall(rb"enroll (-?\d+): ([^\r]*)", bytes(h.text))

note("40 enrollments against a peer that answers with junk all end in an error",
     len(got) >= 40 and all(g[0] != b"0" for g in got), sorted(set(g[1] for g in got))[:4])

alive(chip, h, "after the junk TLS peer")

h.mode = "stall"
mark = len(h.text)

for _ in range(450):
    chip.run_ms(100)

    if b"Bao ECU engine node\r\n" in bytes(h.text[mark:]):
        break

tail = bytes(h.text[mark:])

note("a bridge that goes silent: the node gives up and restarts as the ECU",
     b"service: no bridge" in tail and b"Bao ECU engine node\r\n" in tail and b"self tests passed" in tail
     or (b"service: no bridge" in tail and b"Bao ECU engine node\r\n" in tail), tail[-80:])

note("key and records unchanged at the end", bytes(chip.read(VAULT, 256)) == vault
     and bytes(chip.read(CERT, 8)) == cert and bytes(chip.read(STAGED, 12)) == staged, "")

print("seed %d: %d passed, %d failed" % (SEED, sum(results), len(results) - sum(results)))
