# fuzz_bridge.py: fuzz of the PC side bridge, from the side of a hostile or
# noisy board
#
# Copyright (c) 2026 Armstrong Subero
# SPDX-License-Identifier: Apache-2.0

import os
import random
import socket
import sys

HERE = os.path.dirname(os.path.abspath(__file__))

sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "panel"))

import fleet_bridge
from fleet_bridge import Bridge

SEED = int(sys.argv[1]) if len(sys.argv) > 1 else 1
rnd = random.Random(SEED)
opened = []

class FakeSock:
    def __init__(self):
        self.sent = 0

    def setblocking(self, on):
        pass

    def settimeout(self, t):
        pass

    def sendall(self, data):
        self.sent += len(data)

        if rnd.randrange(50) == 0:
            raise OSError("reset")

    def recv(self, n):
        pick = rnd.randrange(4)

        if pick == 0:
            raise BlockingIOError()

        if pick == 1:
            return b""

        return os.urandom(rnd.randrange(1, n + 1))

    def close(self):
        pass


def fake_connect(addr, timeout=None):
    opened.append(addr)

    if rnd.randrange(5) == 0:
        raise OSError("refused")

    return FakeSock()


socket.create_connection = fake_connect
fleet_bridge.socket.create_connection = fake_connect


def frame(kind, payload, good=True):
    n = len(payload)
    check = kind ^ (n & 0xFF) ^ (n >> 8)

    for b in payload:
        check ^= b

    if not good:
        check ^= 0x5A

    return bytes([0xA5, kind, n & 0xFF, n >> 8]) + payload + bytes([check])


def replies_ok(out):
    i = 0
    n = 0

    while i < len(out):
        if out[i] != 0xA5 or i + 5 > len(out):
            return -1

        size = out[i + 2] | (out[i + 3] << 8)
        body = out[i + 1:i + 4 + size]
        check = 0

        for b in body:
            check ^= b

        if i + 5 + size > len(out) or check != out[i + 4 + size] or size > 1025:
            return -1

        i += 5 + size
        n += 1

    return n


results = []


def note(name, ok, got=""):
    results.append(bool(ok))
    print("%s  %s   %s" % ("PASS" if ok else "FAIL", name, got))


# 1. Random bytes in random chunks.
out = bytearray()
now = [0.0]
b = Bridge(out.extend, lambda d: None, clock=lambda: now[0])
fed = 0
worst = 0

for _ in range(20000):
    chunk = os.urandom(rnd.randrange(1, 200))

    b.feed(chunk)

    fed += len(chunk)
    worst = max(worst, len(b.rx))
    now[0] += rnd.choice([0.0, 0.01, 0.6])

note("random bytes: no exception, every reply well formed",
     replies_ok(bytes(out)) >= 0, "%d bytes fed, %d frames taken, %d replies, %d connections asked"
     % (fed, b.frames, replies_ok(bytes(out)), len(opened)))

note("receive buffer stays bounded", worst <= fleet_bridge.MAX_PAYLOAD + 5, worst)

# 2. Console text and good frames mixed: text comes through whole, frames are all answered.
out = bytearray()
text = bytearray()
b = Bridge(out.extend, text.extend, clock=lambda: 0.0)
stream = bytearray()
want_text = bytearray()
frames = 0

for _ in range(5000):
    if rnd.randrange(2):
        t = bytes(rnd.choice(b"abcdefghij 0123456789\r\n:,-") for _ in range(rnd.randrange(1, 60)))
        stream += t
        want_text += t
    else:
        kind = rnd.choice([1, 2, 3, 4, 5])

        payload = {1: b"host.example:8443", 2: os.urandom(rnd.randrange(0, 1025)),
                   3: bytes([rnd.randrange(256), rnd.randrange(5)]), 4: b"", 5: b""}[kind]

        stream += frame(kind, payload)
        frames += 1

i = 0

while i < len(stream):
    n = rnd.randrange(1, 300)

    b.feed(bytes(stream[i:i + n]))

    i += n

note("text and frames mixed: text whole, every frame answered once",
     bytes(text) == bytes(want_text) and b.frames == frames and replies_ok(bytes(out)) == frames,
     "%d frames, %d text bytes" % (frames, len(want_text)))

# 3. Hostile frames: wrong checksums, unknown types, wrong sizes, giant lengths, bad OPEN text.
out = bytearray()
b = Bridge(out.extend, lambda d: None, clock=lambda: 0.0)

b.type("check\n" * 40)

for _ in range(50000):
    pick = rnd.randrange(7)

    if pick == 0:
        b.feed(frame(rnd.randrange(256), os.urandom(rnd.randrange(0, 64))))
    elif pick == 1:
        b.feed(frame(rnd.choice([1, 2, 3, 4, 5]), os.urandom(rnd.randrange(0, 64)), good=False))
    elif pick == 2:
        b.feed(frame(1, os.urandom(rnd.randrange(0, 80))))
    elif pick == 3:
        b.feed(frame(3, os.urandom(rnd.randrange(0, 6))))
    elif pick == 4:
        b.feed(bytes([0xA5, rnd.randrange(256), 0xFF, 0xFF]) + os.urandom(rnd.randrange(0, 30)))
    elif pick == 5:
        b.feed(frame(2, os.urandom(1024))[:rnd.randrange(1, 1000)])
        b.rx.clear()
    else:
        b.feed(frame(5, b""))

note("hostile frames: no exception, every reply well formed, replies never above 1025 bytes",
     replies_ok(bytes(out)) >= 0, "%d taken, %d dropped" % (b.frames, b.bad_frames))

print("seed %d: %d passed, %d failed" % (SEED, sum(results), len(results) - sum(results)))
