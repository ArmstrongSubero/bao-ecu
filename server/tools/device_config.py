#!/usr/bin/env python3
"""
device_config.py: make fleet_config.h for the Dabao fleet_client example

Copyright (c) 2026 Armstrong Subero
SPDX-License-Identifier: Apache-2.0

  python device_config.py CA_DIR HOST PORT RELEASE_PUBKEY_HEX VERSION > fleet_config.h

CA_DIR is the folder fleet_ca.py made (only root.crt is read). VERSION is
the release number the firmware being built will carry; sign the build
with the same number. Needs: pip install cryptography
"""

import os
import sys

from cryptography import x509
from cryptography.hazmat.primitives import serialization


def c_bytes(data):
    rows = []

    for i in range(0, len(data), 12):
        rows.append("    " + ", ".join("0x%02x" % b for b in data[i:i + 12]) + ",")

    return "\n".join(rows)


def main(argv):
    if len(argv) != 6:
        print(__doc__)

        return 1

    ca_dir, host, port, pub_hex, version = argv[1:]

    with open(os.path.join(ca_dir, "root.crt"), "rb") as f:
        der = x509.load_pem_x509_certificate(f.read()).public_bytes(serialization.Encoding.DER)

    pub = bytes.fromhex(pub_hex)

    if len(pub) != 32:
        print("the release public key is 64 hex digits")

        return 1

    print("/*")
    print(" * fleet_config.h: server and keys for this fleet, made by device_config.py")
    print(" */")
    print("")
    print("#ifndef FLEET_CONFIG_H")
    print("#define FLEET_CONFIG_H")
    print("")
    print("#include <stdint.h>")
    print("")
    print('#define FLEET_HOST             "%s"' % host)
    print("#define FLEET_PORT             %d" % int(port))
    print("#define FLEET_RUNNING_VERSION  %du" % int(version))
    print("")
    print("static const uint8_t fleet_root_ca[%d] = {" % len(der))
    print(c_bytes(der))
    print("};")
    print("")
    print("static const uint8_t fleet_release_pub[32] = {")
    print(c_bytes(pub))
    print("};")
    print("")
    print("#endif")

    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
