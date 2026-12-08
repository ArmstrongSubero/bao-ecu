# canbus.py: several emulated Dabaos on one CAN bus
#
# Copyright (c) 2026 Armstrong Subero
# SPDX-License-Identifier: Apache-2.0

import os
import sys

BIT = 700          # aclk cycles per bit at 500 kbit/s
STEP = 35          # 100 ns, about the loop delay of a transceiver

def crc15(bits):
    c = 0

    for b in bits:
        t = ((c >> 14) ^ b) & 1
        c = (c << 1) & 0x7FFF

        if t:
            c ^= 0x4599

    return c


def frame_bits(ident, data, ack=1):
    """Stuffed bit list of a standard data frame, ending after the EOF."""

    body = [0] + [(ident >> i) & 1 for i in range(10, -1, -1)] + [0, 0, 0]
    body += [(len(data) >> i) & 1 for i in range(3, -1, -1)]

    for byte in data:
        body += [(byte >> i) & 1 for i in range(7, -1, -1)]

    c = crc15(body)
    body += [(c >> i) & 1 for i in range(14, -1, -1)]
    out, run, last = [], 0, None

    for b in body:
        out.append(b)

        run = run + 1 if b == last else 1
        last = b

        if run == 5:
            out.append(1 - b)

            last = 1 - b
            run = 1

    return out + [1, ack, 1] + [1] * 7


class Bus:
    def __init__(self, baoemu_python, tx="PB4", rx="PB5"):
        sys.path.insert(0, baoemu_python)

        from baoemu import Bao

        self.Bao = Bao
        self.tx_bit = int(tx[2:])
        self.rx = rx
        self.nodes = []
        self.steps = 0
        self.inject = []           # (first step, bit list)
        self.forced = []           # (first step, last step) held dominant
        self.trace = [(0, 1)]      # (step, level) changes of the bus
        self.level = 1

    def add(self, elf, rram=None, setup=None):
        chip = self.Bao(fast_forward=False)

        chip.set_stop_on_exception(False)

        if rram:
            chip.rram_load(rram)

        chip.set_input("PB12", 1)   # pulled up on both boards

        if setup:
            setup(chip)

        chip.load(elf)

        node = {"chip": chip, "tx": 1, "t0": self.steps * STEP}

        def on_gpio(port, out, oe, node=node):
            if port == 1:
                node["tx"] = ((out >> self.tx_bit) & 1) if (oe >> self.tx_bit) & 1 else 1

        chip.on_gpio(on_gpio)

        node["cb"] = on_gpio

        chip.set_input(self.rx, 1)
        self.nodes.append(node)

        return chip

    def restart(self, chip, elf, rram=None):
        """Power cycle a node: the old chip goes, a new one starts now."""

        self.nodes = [n for n in self.nodes if n["chip"] is not chip]

        if not rram:
            import tempfile

            rram = os.path.join(tempfile.mkdtemp(), "node.rram")

        chip.rram_save(rram)
        chip.close()

        return self.add(elf, rram=rram)

    def send(self, ident, data, after_steps=0):
        """Queue a forged frame; it starts once the bus has been idle."""

        self.inject.append({"bits": frame_bits(ident, data), "at": None,
                            "not_before": self.steps + after_steps})

    def send_raw(self, bits, after_steps=0):
        """Queue any bit list, for frames that break the rules."""

        self.inject.append({"bits": list(bits), "at": None,
                            "not_before": self.steps + after_steps})

    def force_dominant(self, after_steps, bit_times=1):
        """Hold the bus dominant for some bit times, as a disturbance."""

        first = self.steps + after_steps

        self.forced.append((first, first + (bit_times * BIT) // STEP))

    def _inject_level(self):
        if not self.inject:
            return 1

        f = self.inject[0]

        if f["at"] is None:
            idle_for = self.steps - self.trace[-1][0]

            if (self.level == 1 and idle_for * STEP >= 11 * BIT
                    and self.steps >= f["not_before"]):
                f["at"] = self.steps
            else:
                return 1

        n = ((self.steps - f["at"]) * STEP) // BIT

        if n >= len(f["bits"]):
            self.inject.pop(0)

            return 1

        return f["bits"][n]

    def run(self, steps):
        for _ in range(steps):
            self.steps += 1

            for n in self.nodes:
                behind = self.steps * STEP - n["t0"] - n["chip"].cycles

                if behind > 0:
                    n["chip"].run(behind)

            lvl = self._inject_level()

            for first, last in self.forced:
                if first <= self.steps < last:
                    lvl = 0

            for n in self.nodes:
                lvl &= n["tx"]

            if lvl != self.level:
                self.level = lvl

                self.trace.append((self.steps, lvl))

            for n in self.nodes:
                n["chip"].set_input(self.rx, lvl)

    def run_ms(self, ms):
        self.run(int(ms * 350000 / STEP))

    def run_alone(self, chip, ms):
        """Run one node while the bus and the other nodes stand still."""
        chip.run(int(ms * 350000))

        for n in self.nodes:
            if n["chip"] is chip:
                n["t0"] = self.steps * STEP - chip.cycles

    def frames(self):
        """Decode every frame on the bus from the level trace."""

        tr = self.trace
        out = []

        def level_at(cyc, hint=[0]):
            i = hint[0]

            while i + 1 < len(tr) and tr[i + 1][0] * STEP <= cyc:
                i += 1

            while i > 0 and tr[i][0] * STEP > cyc:
                i -= 1

            hint[0] = i

            return tr[i][1]

        i = 1
        busy_until = 0

        while i < len(tr):
            step, lvl = tr[i]
            t0 = step * STEP
            i += 1

            if lvl != 0 or t0 < busy_until:
                continue

            bits, raw, run, last, skip, err = [], 0, 0, 1, False, None
            need = None

            while True:
                b = level_at(t0 + raw * BIT + BIT // 2)
                raw += 1

                if skip:
                    if b == last:
                        err = "stuff error"

                        break

                    skip, last, run = False, b, 1

                    continue

                if need is not None and len(bits) >= need:
                    break

                bits.append(b)

                run = run + 1 if b == last else 1
                last = b

                if run == 5:
                    skip = True

                if len(bits) == 19:
                    dlc = int("".join(map(str, bits[15:19])), 2)
                    need = 19 + 8 * min(dlc, 8) + 15

            f = {"t_ms": t0 / 350000.0, "err": err}

            if err is None:
                ack = level_at(t0 + raw * BIT + BIT // 2)
                dlc = min(int("".join(map(str, bits[15:19])), 2), 8)
                f["id"] = int("".join(map(str, bits[1:12])), 2)

                f["data"] = bytes(int("".join(map(str, bits[19 + 8 * k:27 + 8 * k])), 2)
                                  for k in range(dlc))

                f["crc_ok"] = crc15(bits[:-15]) == int("".join(map(str, bits[-15:])), 2)
                f["acked"] = ack == 0
                busy_until = t0 + (raw + 9) * BIT
            else:
                busy_until = t0 + (raw + 8) * BIT

            out.append(f)

        return out


VAULT_BASE = 0x603D9000
PAIR_BASE = 0x603CA000


def provision(first, second):
    """Give two fresh chips a vault key each and pair them, before they run.

    This is what a production line would leave behind: each board with its
    own P256 key in the key vault page and the other board's public key in
    its pairing record. Returns the two public keys.
    """

    import hashlib
    import struct
    from cryptography.hazmat.primitives.asymmetric import ec

    pubs = []

    for chip in (first, second):
        key = ec.generate_private_key(ec.SECP256R1())
        priv = key.private_numbers().private_value.to_bytes(32, "big")
        n = key.public_key().public_numbers()
        pub = n.x.to_bytes(32, "big") + n.y.to_bytes(32, "big")
        body = struct.pack("<II", 0x31564B42, 0x82) + priv + pub

        chip.write(VAULT_BASE, body + hashlib.sha256(body).digest())
        pubs.append(pub)

    for chip, peer in ((first, pubs[1]), (second, pubs[0])):
        magic = struct.pack("<I", 0x31525042)
        d = hashlib.sha256(magic + peer).digest()

        chip.write(PAIR_BASE, magic + peer + bytes([d[3], d[2], d[1], d[0]]))

    return pubs


def session_key(chip):
    """The MAC key a chip holds in RAM right now, or None."""

    if not int.from_bytes(bytes(chip.read(chip.symbol("ecu_key_ready"), 4)), "little"):
        return None

    return bytes(chip.read(chip.symbol("ecu_key"), 16))


def key_segments(kind, payload):
    """A key manager message as the data of its CAN frames."""

    out = []

    for seg in range((len(payload) + 6) // 7):
        part = payload[seg * 7:seg * 7 + 7]

        out.append(bytes([(kind << 5) | seg]) + part + bytes(7 - len(part)))

    return out


def key_messages(frames, ident):
    """Whole key manager messages sent on one identifier: (type, bytes, time)."""

    sizes = {1: 64, 2: 32, 3: 96, 4: 64, 5: 7}
    out = []
    kind, buf, want = 0, b"", 0

    for f in frames:
        if f["err"] or f["id"] != ident or len(f["data"]) != 8:
            continue

        d = bytes(f["data"])
        k, seg = d[0] >> 5, d[0] & 0x1F

        if seg == 0:
            kind, buf, want = k, b"", 0

        if k != kind or seg != want or k not in sizes:
            kind = 0

            continue

        buf += d[1:]
        want += 1

        if len(buf) >= sizes[k]:
            out.append((k, buf[:sizes[k]], f["t_ms"]))

            kind = 0

    return out


def show(frames):
    for f in frames:
        if f["err"]:
            print("%9.3f ms  %s" % (f["t_ms"], f["err"]))
        else:
            print("%9.3f ms  id 0x%03X  %-23s  crc %s  %s" % (
                f["t_ms"], f["id"], f["data"].hex(" ").upper(),
                "ok" if f["crc_ok"] else "BAD", "acked" if f["acked"] else "no ack"))
