"""
ca.py: device certificates, release checks and the enrollment protocol

Copyright (c) 2026 Armstrong Subero
SPDX-License-Identifier: Apache-2.0

The server holds only the intermediate CA. The root key and the release
signing key stay on your own machine (tools/fleet_ca.py, tools/sign_release.py).

Enrollment, as the board sends it (text, one field per line):

  serial  16 hex digits, the first 8 bytes of SHA256(pub)
  pub     128 hex digits, the P256 public key x then y
  pop     128 hex digits, ECDSA P256 signature r then s over
          SHA256("BAOFLEET ENROLL" + serial + pub)
  mac     64 hex digits, HMAC SHA256 over serial + pub, keyed with
          SHA256 of the enrollment code
"""

import datetime
import hashlib
import hmac
import secrets
import struct

from cryptography import x509
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID
from django.conf import settings

ENROLL_LABEL = b"BAOFLEET ENROLL"
CODE_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"

RELEASE_MAGIC = b"BAOU"
RELEASE_HDR = 16
RELEASE_SIG = 64


class EnrollError(Exception):
    pass


def new_enroll_code():
    """A 10 character code for the bench, and the key the server keeps."""

    code = "".join(secrets.choice(CODE_ALPHABET) for _ in range(10))

    return code, enroll_key(code)


def enroll_key(code):
    return hashlib.sha256(code.strip().upper().encode()).hexdigest()


def serial_of(pub_raw):
    return hashlib.sha256(pub_raw).digest()[:8].hex()


def parse_fields(body):
    fields = {}

    for line in body.decode("ascii", "replace").splitlines():
        parts = line.strip().split(" ", 1)

        if len(parts) == 2:
            fields[parts[0]] = parts[1].strip()

    return fields


def check_enrollment(fields, stored_key_hex):
    """Checks a request against the stored enrollment key. Returns the
    public key as a cryptography object."""

    try:
        serial = fields["serial"].lower()
        pub_raw = bytes.fromhex(fields["pub"])
        pop = bytes.fromhex(fields["pop"])
        mac = bytes.fromhex(fields["mac"])
    except (KeyError, ValueError):
        raise EnrollError("bad request")

    if len(pub_raw) != 64 or len(pop) != 64 or len(mac) != 32:
        raise EnrollError("bad request")

    if serial_of(pub_raw) != serial:
        raise EnrollError("serial does not match key")

    want = hmac.new(bytes.fromhex(stored_key_hex), serial.encode() + pub_raw,
                    hashlib.sha256).digest()

    if not hmac.compare_digest(want, mac):
        raise EnrollError("wrong code")

    try:
        pub = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), b"\x04" + pub_raw)
    except ValueError:
        raise EnrollError("bad key")

    sig = encode_dss_signature(int.from_bytes(pop[:32], "big"), int.from_bytes(pop[32:], "big"))

    try:
        pub.verify(sig, ENROLL_LABEL + serial.encode() + pub_raw, ec.ECDSA(hashes.SHA256()))
    except InvalidSignature:
        raise EnrollError("bad proof of key")

    return pub


def _load_ca():
    d = settings.FLEET_CA_DIR

    with open(d / "intermediate.key", "rb") as f:
        key = serialization.load_pem_private_key(f.read(), password=None)

    with open(d / "intermediate.crt", "rb") as f:
        cert = x509.load_pem_x509_certificates(f.read())[0]

    return key, cert


def issue_device_cert(serial, pub):
    ca_key, ca = _load_ca()
    now = datetime.datetime.now(datetime.timezone.utc)

    cert = (
        x509.CertificateBuilder()
        .subject_name(x509.Name([
            x509.NameAttribute(NameOID.ORGANIZATION_NAME, "Bao Fleet"),
            x509.NameAttribute(NameOID.COMMON_NAME, serial),
        ]))
        .issuer_name(ca.subject)
        .public_key(pub)
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(minutes=5))
        .not_valid_after(now + datetime.timedelta(days=settings.FLEET_CERT_DAYS))
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .add_extension(x509.KeyUsage(
            digital_signature=True, content_commitment=False, key_encipherment=False,
            data_encipherment=False, key_agreement=False, key_cert_sign=False,
            crl_sign=False, encipher_only=False, decipher_only=False), critical=True)
        .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.CLIENT_AUTH]), critical=False)
        .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_key.public_key()),
                       critical=False)
        .sign(ca_key, hashes.SHA256())
    )

    return cert


def fingerprint(cert):
    return hashlib.sha256(cert.public_bytes(serialization.Encoding.DER)).hexdigest()


def check_release(data):
    """Returns the release version of a signed image, or raises ValueError."""

    if len(data) < RELEASE_HDR + RELEASE_SIG or data[:4] != RELEASE_MAGIC:
        raise ValueError("Not a release image (made by sign_release.py).")

    version, length, _ = struct.unpack("<III", data[4:16])

    if version == 0 or len(data) != RELEASE_HDR + length + RELEASE_SIG:
        raise ValueError("The release header is damaged.")

    if not settings.FLEET_RELEASE_PUBKEY:
        raise ValueError("FLEET_RELEASE_PUBKEY is not set.")

    try:
        Ed25519PublicKey.from_public_bytes(bytes.fromhex(settings.FLEET_RELEASE_PUBKEY)).verify(
            data[RELEASE_HDR + length:], data[:RELEASE_HDR + length])
    except InvalidSignature:
        raise ValueError("The signature does not match the release key.")

    return version
