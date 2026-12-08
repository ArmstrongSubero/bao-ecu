#!/usr/bin/env python3
"""
fleet_ca.py: certificate authority for a Bao Fleet server

Copyright (c) 2026 Armstrong Subero
SPDX-License-Identifier: Apache-2.0

Run this on your own machine, never on the server.

  python fleet_ca.py root OUTDIR
      Makes the root CA (root.key, root.crt). Keep root.key offline.

  python fleet_ca.py intermediate OUTDIR
      Makes the intermediate CA the server signs device certificates
      with (intermediate.key, intermediate.crt), signed by the root in
      OUTDIR, and client_ca.crt (intermediate and root together, for
      nginx). Copy intermediate.key, intermediate.crt, root.crt and
      client_ca.crt to the server's ca folder.

  python fleet_ca.py server OUTDIR HOSTNAME
      Makes the TLS certificate devices see on the device port
      (device.key, device.crt with the intermediate appended), signed
      by the intermediate in OUTDIR.

  python fleet_ca.py all OUTDIR HOSTNAME
      All three, for a test setup.

  python fleet_ca.py header OUTDIR
      Prints root.crt as a C array for the device firmware.

Every key is ECDSA P256. Needs: pip install cryptography
"""

import datetime
import os
import sys

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

ORG = "Bao Fleet"


def _now():
    return datetime.datetime.now(datetime.timezone.utc)


def _write_key(path, key):
    data = key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    )

    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)

    with os.fdopen(fd, "wb") as f:
        f.write(data)


def _write_certs(path, *certs):
    with open(path, "wb") as f:
        for c in certs:
            f.write(c.public_bytes(serialization.Encoding.PEM))


def load_key(path):
    with open(path, "rb") as f:
        return serialization.load_pem_private_key(f.read(), password=None)


def load_cert(path):
    with open(path, "rb") as f:
        return x509.load_pem_x509_certificates(f.read())[0]


def _name(cn):
    return x509.Name(
        [
            x509.NameAttribute(NameOID.ORGANIZATION_NAME, ORG),
            x509.NameAttribute(NameOID.COMMON_NAME, cn),
        ]
    )


def _ca_cert(subject, issuer, pub, signer, years, path_len, issuer_pub):
    now = _now()

    return (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(issuer)
        .public_key(pub)
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(minutes=5))
        .not_valid_after(now + datetime.timedelta(days=365 * years))
        .add_extension(
            x509.BasicConstraints(ca=True, path_length=path_len), critical=True
        )
        .add_extension(
            x509.KeyUsage(
                digital_signature=False,
                content_commitment=False,
                key_encipherment=False,
                data_encipherment=False,
                key_agreement=False,
                key_cert_sign=True,
                crl_sign=True,
                encipher_only=False,
                decipher_only=False,
            ),
            critical=True,
        )
        .add_extension(x509.SubjectKeyIdentifier.from_public_key(pub), critical=False)
        .add_extension(
            x509.AuthorityKeyIdentifier.from_issuer_public_key(issuer_pub),
            critical=False,
        )
        .sign(signer, hashes.SHA256())
    )


def make_root(outdir):
    os.makedirs(outdir, exist_ok=True)

    key = ec.generate_private_key(ec.SECP256R1())
    name = _name("Bao Fleet Root CA")
    cert = _ca_cert(name, name, key.public_key(), key, 20, 1, key.public_key())

    _write_key(os.path.join(outdir, "root.key"), key)
    _write_certs(os.path.join(outdir, "root.crt"), cert)


def make_intermediate(outdir):
    root_key = load_key(os.path.join(outdir, "root.key"))
    root = load_cert(os.path.join(outdir, "root.crt"))
    key = ec.generate_private_key(ec.SECP256R1())

    cert = _ca_cert(
        _name("Bao Fleet Device CA"),
        root.subject,
        key.public_key(),
        root_key,
        10,
        0,
        root_key.public_key(),
    )

    _write_key(os.path.join(outdir, "intermediate.key"), key)
    _write_certs(os.path.join(outdir, "intermediate.crt"), cert)
    _write_certs(os.path.join(outdir, "client_ca.crt"), cert, root)


def make_server(outdir, hostname):
    ca_key = load_key(os.path.join(outdir, "intermediate.key"))
    ca = load_cert(os.path.join(outdir, "intermediate.crt"))
    key = ec.generate_private_key(ec.SECP256R1())
    now = _now()

    cert = (
        x509.CertificateBuilder()
        .subject_name(_name(hostname))
        .issuer_name(ca.subject)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(minutes=5))
        .not_valid_after(now + datetime.timedelta(days=365 * 5))
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .add_extension(
            x509.SubjectAlternativeName([x509.DNSName(hostname)]), critical=False
        )
        .add_extension(
            x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False
        )
        .add_extension(
            x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_key.public_key()),
            critical=False,
        )
        .sign(ca_key, hashes.SHA256())
    )

    _write_key(os.path.join(outdir, "device.key"), key)
    _write_certs(os.path.join(outdir, "device.crt"), cert, ca)


def c_header(outdir):
    der = load_cert(os.path.join(outdir, "root.crt")).public_bytes(
        serialization.Encoding.DER
    )

    lines = [
        "/* Bao Fleet root CA, made by fleet_ca.py */",
        "static const unsigned char fleet_root_ca[%d] = {" % len(der),
    ]

    for i in range(0, len(der), 12):
        lines.append("    " + ", ".join("0x%02x" % b for b in der[i : i + 12]) + ",")

    lines.append("};")

    return "\n".join(lines) + "\n"


def main(argv):
    if len(argv) < 3:
        print(__doc__)

        return 1

    cmd, outdir = argv[1], argv[2]

    if cmd == "root":
        make_root(outdir)
    elif cmd == "intermediate":
        make_intermediate(outdir)
    elif cmd == "server" and len(argv) == 4:
        make_server(outdir, argv[3])
    elif cmd == "all" and len(argv) == 4:
        make_root(outdir)
        make_intermediate(outdir)
        make_server(outdir, argv[3])
    elif cmd == "header":
        sys.stdout.write(c_header(outdir))
    else:
        print(__doc__)

        return 1

    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
