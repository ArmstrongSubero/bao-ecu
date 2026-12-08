#!/usr/bin/env python3
"""
sim_device.py: a simulated Bao Fleet device for testing a server

Copyright (c) 2026 Armstrong Subero
SPDX-License-Identifier: Apache-2.0

Does what the Dabao firmware does, in Python, so a server can be tested
without a board. The state (key, certificate, installed release) lives in
a folder, standing in for the board's RRAM.

  python sim_device.py STATE serial
  python sim_device.py STATE enroll CODE
  python sim_device.py STATE check
      Fetches the manifest, downloads a newer release, checks its
      signature and version, "installs" it and sends a heartbeat.

Settings come from these environment variables:
  FLEET_HOST            device host name          (default localhost)
  FLEET_PORT            device port               (default 8443)
  FLEET_ROOT            root.crt to trust         (default ca/root.crt)
  FLEET_RELEASE_PUBKEY  release key, hex          (required for check)

Needs: pip install cryptography
"""

import hashlib
import hmac
import http.client
import os
import ssl
import struct
import sys

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature

HOST = os.environ.get("FLEET_HOST", "localhost")
PORT = int(os.environ.get("FLEET_PORT", "8443"))
ROOT = os.environ.get("FLEET_ROOT", "ca/root.crt")


class Device:
    def __init__(self, state):
        self.state = state

        os.makedirs(state, exist_ok=True)

        kp = os.path.join(state, "key.pem")

        if not os.path.exists(kp):
            key = ec.generate_private_key(ec.SECP256R1())

            with open(kp, "wb") as f:
                f.write(key.private_bytes(serialization.Encoding.PEM,
                                          serialization.PrivateFormat.PKCS8,
                                          serialization.NoEncryption()))

        with open(kp, "rb") as f:
            self.key = serialization.load_pem_private_key(f.read(), password=None)

        pt = self.key.public_key().public_bytes(serialization.Encoding.X962,
                                                serialization.PublicFormat.UncompressedPoint)

        self.pub = pt[1:]
        self.serial = hashlib.sha256(self.pub).digest()[:8].hex()

    def path(self, name):
        return os.path.join(self.state, name)

    def version(self):
        try:
            with open(self.path("version")) as f:
                return int(f.read())
        except (OSError, ValueError):
            return 1

    def _ctx(self, with_cert):
        ctx = ssl.create_default_context(cafile=ROOT)
        ctx.minimum_version = ssl.TLSVersion.TLSv1_2

        if with_cert:
            ctx.load_cert_chain(self.path("cert.pem"), self.path("key.pem"))

        return ctx

    def request(self, method, url, body=None, with_cert=True):
        conn = http.client.HTTPSConnection(HOST, PORT, context=self._ctx(with_cert), timeout=20)

        conn.request(method, url, body=body, headers={"Connection": "close"})

        r = conn.getresponse()
        data = r.read()

        conn.close()

        return r.status, data

    def enroll(self, code):
        k = hashlib.sha256(code.strip().upper().encode()).digest()
        mac = hmac.new(k, self.serial.encode() + self.pub, hashlib.sha256).digest()

        der = self.key.sign(b"BAOFLEET ENROLL" + self.serial.encode() + self.pub,
                            ec.ECDSA(hashes.SHA256()))

        r, s = decode_dss_signature(der)
        pop = r.to_bytes(32, "big") + s.to_bytes(32, "big")

        body = "serial %s\npub %s\npop %s\nmac %s\n" % (self.serial, self.pub.hex(),
                                                       pop.hex(), mac.hex())

        status, data = self.request("POST", "/device/v1/enroll", body.encode(), with_cert=False)

        if status != 200:
            return status, data.decode(errors="replace").strip()

        from cryptography import x509

        cert = x509.load_der_x509_certificate(data)

        with open(self.path("cert.pem"), "wb") as f:
            f.write(cert.public_bytes(serialization.Encoding.PEM))

        return status, "enrolled"

    def check(self, pubkey_hex):
        status, data = self.request("GET", "/device/v1/manifest")

        if status != 200:
            return "manifest refused %d %s" % (status, data.decode(errors="replace").strip())

        fields = dict(l.split(" ", 1) for l in data.decode().splitlines() if " " in l)
        offered = int(fields.get("release", "0"))
        result = "up to date at %d" % self.version()

        if offered > self.version():
            status, img = self.request("GET", "/device/v1/image/%d" % offered)

            if status != 200:
                return "download refused %d" % status

            if hashlib.sha256(img).hexdigest() != fields.get("sha256"):
                return "download damaged"

            version, length, _ = struct.unpack("<III", img[4:16])

            try:
                Ed25519PublicKey.from_public_bytes(bytes.fromhex(pubkey_hex)).verify(
                    img[16 + length:], img[:16 + length])
            except InvalidSignature:
                return "bad signature, image refused"

            if img[:4] != b"BAOU" or version != offered or version <= self.version():
                return "image refused"

            with open(self.path("version"), "w") as f:
                f.write(str(version))

            result = "installed release %d" % version

        status, _ = self.request("POST", "/device/v1/heartbeat",
                                 ("version %d\nstatus ok\n" % self.version()).encode())

        return result + ", heartbeat %d" % status


def main(argv):
    if len(argv) < 3:
        print(__doc__)

        return 1

    dev = Device(argv[1])

    if argv[2] == "serial":
        print(dev.serial)
    elif argv[2] == "enroll" and len(argv) == 4:
        print(*dev.enroll(argv[3]))
    elif argv[2] == "check":
        print(dev.check(os.environ["FLEET_RELEASE_PUBKEY"]))
    else:
        print(__doc__)

        return 1

    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
