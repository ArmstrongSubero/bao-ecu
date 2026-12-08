# fleet_bridge.py: the Bao Fleet network bridge
#
# Copyright (c) 2026 Armstrong Subero
# SPDX-License-Identifier: Apache-2.0
#

import socket
import time

SYNC = 0xA5
MAX_PAYLOAD = 1024 + 16
STALE_S = 0.5
CONNECT_S = 5.0
SEND_S = 5.0


class Bridge:
    def __init__(self, write, on_text=None, clock=time.monotonic):
        self.write = write
        self.on_text = on_text
        self.clock = clock
        self.rx = bytearray()
        self.rx_at = 0.0
        self.sock = None
        self.closed = False
        self.typed = bytearray()
        self.frames = 0
        self.bad_frames = 0
        self.last_frame_at = None
        self.peer = ""

    def type(self, text):
        self.typed += text.encode("ascii", "replace")

    def in_session(self, within_s=2.0):
        if self.last_frame_at is None:
            return False

        return self.clock() - self.last_frame_at <= within_s

    def feed(self, data):
        now = self.clock()
        text = bytearray()

        if self.rx and now - self.rx_at > STALE_S:
            self.rx.clear()

            self.bad_frames += 1

        for b in data:
            if not self.rx and b != SYNC:
                text.append(b)

                continue

            self.rx.append(b)

            self.rx_at = now

            if len(self.rx) < 4:
                continue

            n = self.rx[2] | (self.rx[3] << 8)

            if n > MAX_PAYLOAD:
                self.rx.clear()

                self.bad_frames += 1

                continue

            if len(self.rx) == 4 + n + 1:
                frame = bytes(self.rx)

                self.rx.clear()
                self._frame(frame)

        if text and self.on_text:
            self.on_text(bytes(text))

    def close(self):
        if self.sock:
            try:
                self.sock.close()
            except OSError:
                pass

        self.sock = None

    def _reply(self, kind, payload=b""):
        n = len(payload)
        check = kind ^ (n & 0xFF) ^ (n >> 8)

        for b in payload:
            check ^= b

        self.write(bytes([SYNC, kind, n & 0xFF, n >> 8])
                   + payload + bytes([check]))

    def _frame(self, frame):
        kind = frame[1]
        payload = frame[4:-1]
        check = kind ^ frame[2] ^ frame[3]

        for b in payload:
            check ^= b

        if check != frame[-1]:
            self.bad_frames += 1

            return

        self.frames += 1
        self.last_frame_at = self.clock()

        if kind == 0x01:
            self._open(payload)
        elif kind == 0x02:
            self._send(payload)
        elif kind == 0x03:
            self._recv(payload)
        elif kind == 0x04:
            self.close()
            self._reply(0x84, b"\x00")
        elif kind == 0x05:
            data = bytes(self.typed[:64])

            del self.typed[:64]

            self._reply(0x85, data)
        else:
            self.bad_frames += 1

    def _open(self, payload):
        self.close()

        try:
            host, port = payload.decode("ascii").rsplit(":", 1)

            self.sock = socket.create_connection((host, int(port)),
                                                 timeout=CONNECT_S)

            self.sock.setblocking(False)

            self.closed = False
            self.peer = "%s:%s" % (host, port)

            self._reply(0x81, b"\x00")
        except (OSError, ValueError, UnicodeError):
            self.sock = None

            self._reply(0x81, b"\x02")

    def _send(self, payload):
        try:
            self.sock.settimeout(SEND_S)
            self.sock.sendall(payload)
            self.sock.setblocking(False)
            self._reply(0x82, b"\x00")
        except (OSError, AttributeError):
            self._reply(0x82, b"\x02")

    def _recv(self, payload):
        data = b""

        if len(payload) != 2:
            self._reply(0x83, b"\x02")

            return

        want = min(payload[0] | (payload[1] << 8), 1024)

        if self.sock and not self.closed and want:
            try:
                data = self.sock.recv(want)

                if data == b"":
                    self.closed = True
            except BlockingIOError:
                data = b""
            except OSError:
                self.closed = True

        if data:
            self._reply(0x83, b"\x00" + data)
        elif self.closed or not self.sock:
            self._reply(0x83, b"\x01")
        else:
            self._reply(0x83, b"\x00")
