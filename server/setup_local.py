# setup_local.py: one step set up of a Bao Fleet server on this PC
#
# Copyright (c) 2026 Armstrong Subero
# SPDX-License-Identifier: Apache-2.0
#
# Run it once in this folder, before docker compose: python setup_local.py
# docker compose -f docker-compose.local.yml up -d --build

import os
import secrets
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
HOST = "localhost"
PORT = "8443"


def run(*args):
    return subprocess.check_output([sys.executable] + list(args), cwd=HERE)


def release_public_key():
    from cryptography.hazmat.primitives import serialization

    from cryptography.hazmat.primitives.asymmetric.ed25519 import (
        Ed25519PrivateKey)

    with open(os.path.join(HERE, "release.key"), "rb") as f:
        key = Ed25519PrivateKey.from_private_bytes(f.read())

    raw = key.public_key().public_bytes(serialization.Encoding.Raw,
                                        serialization.PublicFormat.Raw)

    return raw.hex()


def main():
    if not os.path.isdir(os.path.join(HERE, "ca")):
        run("tools/fleet_ca.py", "all", "ca", HOST)
        print("made ca")

    if not os.path.exists(os.path.join(HERE, "release.key")):
        run("tools/sign_release.py", "keygen", "release.key")
        print("made release.key")

    pub = release_public_key()

    certs = os.path.join(HERE, "certs")

    if not os.path.isdir(certs):
        os.mkdir(certs)

        shutil.copy(os.path.join(HERE, "ca", "device.crt"),
                    os.path.join(certs, "admin.crt"))

        shutil.copy(os.path.join(HERE, "ca", "device.key"),
                    os.path.join(certs, "admin.key"))

        print("made certs")

    env = os.path.join(HERE, ".env")

    if not os.path.exists(env):
        lines = [
            "FLEET_IMAGE=bao-fleet-local",
            "DJANGO_SECRET_KEY=" + secrets.token_urlsafe(48),
            "DJANGO_ALLOWED_HOSTS=localhost,127.0.0.1,web",
            "DJANGO_CSRF_ORIGINS=https://localhost,https://127.0.0.1,"
            "https://localhost:8444,https://127.0.0.1:8444",
            "POSTGRES_DB=fleet",
            "POSTGRES_USER=fleet",
            "POSTGRES_PASSWORD=" + secrets.token_urlsafe(18),
            "FLEET_PROXY_SECRET=" + secrets.token_urlsafe(32),
            "FLEET_RELEASE_PUBKEY=" + pub,
            "FLEET_CERT_DAYS=1825",
            "FLEET_ENROLL_HOURS=24",
        ]

        with open(env, "w", newline="\n") as f:
            f.write("\n".join(lines) + "\n")

        print("made .env")

    header = run("tools/device_config.py", "ca", HOST, PORT, pub, "1")
    places = [os.path.join(HERE, "..", "firmware", "ecu_engine")]

    if len(sys.argv) > 1:
        places.append(os.path.join(sys.argv[1], "examples", "ecu_engine"))

    for place in places:
        if os.path.isdir(place):
            path = os.path.abspath(os.path.join(place, "fleet_config.h"))

            with open(path, "wb") as f:
                f.write(header)

            print("wrote " + path)

    print("")
    print("release public key: " + pub)
    print("")
    print("next:")
    print("  docker compose -f docker-compose.local.yml up -d --build")

    print("  docker compose -f docker-compose.local.yml exec web"
          " python manage.py createsuperuser")

    print("  admin: https://localhost:8444/admin/")


if __name__ == "__main__":
    main()
