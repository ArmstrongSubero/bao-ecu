#!/usr/bin/env python3
"""
sign_release.py: sign firmware releases for a Bao Fleet server

Copyright (c) 2026 Armstrong Subero
SPDX-License-Identifier: Apache-2.0

Run this on your own machine, never on the server. The server and the
devices only ever hold the public key.

  python sign_release.py keygen release.key
      Makes an Ed25519 release signing key and prints the public key
      as hex (for the server's .env) and as a C array (for the firmware).

  python sign_release.py sign release.key VERSION app.bin app_vN.baou
      Wraps app.bin in a signed release image.

  python sign_release.py check PUBKEY_HEX app_vN.baou
      Checks a release image against a public key.

A release image is the format of the SDK's signed_update example:

  offset 0   4 bytes   magic "BAOU"
  offset 4   4 bytes   version, little endian, 1 or more
  offset 8   4 bytes   payload length, little endian
  offset 12  4 bytes   reserved, zero
  offset 16            payload (the firmware .bin)
  then       64 bytes  Ed25519 signature over the header and payload

Needs: pip install cryptography
"""

import os
import struct
import sys

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import serialization

from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
    Ed25519PublicKey,
)

MAGIC = b"BAOU"
HDR = 16
SIG = 64


def pack(key, version, payload):
    body = MAGIC + struct.pack("<III", version, len(payload), 0) + payload

    return body + key.sign(body)


def parse(data, pub_raw):
    """Returns (version, payload) or raises ValueError."""

    if len(data) < HDR + SIG or data[:4] != MAGIC:
        raise ValueError("not a release image")

    version, length, _ = struct.unpack("<III", data[4:16])

    if version == 0 or len(data) != HDR + length + SIG:
        raise ValueError("bad release header")

    try:
        Ed25519PublicKey.from_public_bytes(pub_raw).verify(
            data[HDR + length :], data[: HDR + length]
        )
    except InvalidSignature:
        raise ValueError("bad signature")

    return version, data[HDR : HDR + length]


def _pub_raw(key):
    return key.public_key().public_bytes(
        serialization.Encoding.Raw, serialization.PublicFormat.Raw
    )


def main(argv):
    if len(argv) >= 3 and argv[1] == "keygen":
        key = Ed25519PrivateKey.generate()

        seed = key.private_bytes(
            serialization.Encoding.Raw,
            serialization.PrivateFormat.Raw,
            serialization.NoEncryption(),
        )

        fd = os.open(argv[2], os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)

        with os.fdopen(fd, "wb") as f:
            f.write(seed)

        pub = _pub_raw(key)

        print("FLEET_RELEASE_PUBKEY=" + pub.hex())
        print("static const uint8_t fleet_release_pub[32] = {")

        for i in range(0, 32, 8):
            print("    " + ", ".join("0x%02x" % b for b in pub[i : i + 8]) + ",")

        print("};")

        return 0

    if len(argv) == 6 and argv[1] == "sign":
        with open(argv[2], "rb") as f:
            key = Ed25519PrivateKey.from_private_bytes(f.read())

        with open(argv[4], "rb") as f:
            payload = f.read()

        with open(argv[5], "wb") as f:
            f.write(pack(key, int(argv[3]), payload))

        print("signed release %s, %d byte payload" % (argv[3], len(payload)))

        return 0

    if len(argv) == 4 and argv[1] == "check":
        with open(argv[3], "rb") as f:
            version, payload = parse(f.read(), bytes.fromhex(argv[2]))

        print("good signature, release %d, %d byte payload" % (version, len(payload)))

        return 0

    print(__doc__)

    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
