# fleet_bench.py: the bench chores of a Bao Fleet server, one command each
#
# Copyright (c) 2026 Armstrong Subero
# SPDX-License-Identifier: Apache-2.0

import base64
import os
import subprocess
import sys

HERE = os.environ.get("FLEET_SERVER_DIR",
                      os.path.dirname(os.path.abspath(__file__)))

RUNNER = os.environ.get(
    "FLEET_BENCH_RUNNER",
    "docker compose exec -T web python manage.py shell").split()


def on_server(code):
    """Runs Python inside the server's Django and returns what it printed."""

    r = subprocess.run(RUNNER, input=code.encode(), cwd=HERE,
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE)

    out = r.stdout.decode(errors="replace")
    lines = [l for l in out.splitlines() if l.startswith("BENCH ")]

    if not lines:
        print(out.strip())
        print(r.stderr.decode(errors="replace").strip())
        sys.exit("the server did not answer. Is it up?")

    return [l[6:] for l in lines]


def signed(version, path):
    from cryptography.hazmat.primitives.asymmetric.ed25519 import (
        Ed25519PrivateKey)

    sys.path.insert(0, os.path.join(HERE, "tools"))

    import sign_release

    with open(os.path.join(HERE, "release.key"), "rb") as f:
        key = Ed25519PrivateKey.from_private_bytes(f.read())

    with open(path, "rb") as f:
        payload = f.read()

    return sign_release.pack(key, version, payload)


def enroll(serial):
    code = """
from io import StringIO
from django.core.management import call_command
out = StringIO()
try:
    call_command("fleet_enroll", %r, stdout=out)
    print("BENCH one time code: " + out.getvalue().strip())
except Exception as e:
    print("BENCH " + str(e))
""" % serial

    print("\n".join(on_server(code)))


def release(version, path, damage):
    data = signed(version, path)

    code = """
import base64, hashlib
from django.core.files.uploadedfile import SimpleUploadedFile
from fleet.admin import ReleaseForm
from fleet.models import Release
data = base64.b64decode(%r)
form = ReleaseForm(data={"published": True, "notes": ""},
                   files={"image": SimpleUploadedFile("app_v%d.baou", data)})
if form.is_valid():
    form.save()
    print("BENCH release %d published, %%d bytes" %% len(data))
    if %r:
        r = Release.objects.get(version=%d)
        b = bytearray(open(r.image.path, "rb").read())
        b[100] ^= 1
        open(r.image.path, "wb").write(b)
        r.sha256 = hashlib.sha256(b).hexdigest()
        r.save()
        print("BENCH one byte of it changed on the server, hash updated")
else:
    print("BENCH refused: " + form.errors.as_text().replace("\\n", " "))
""" % (base64.b64encode(data).decode(), version, version, damage, version)

    print("\n".join(on_server(code)))


def revoke(serial):
    code = """
from fleet.models import Device, Event
d = Device.objects.filter(serial=%r).first()
if d is None:
    print("BENCH no such board")
else:
    d.status = Device.REVOKED
    d.save()
    Event.objects.create(device=d, kind="revoked", detail="fleet_bench")
    print("BENCH revoked " + d.serial)
""" % serial.strip().lower()

    print("\n".join(on_server(code)))


def status():
    code = """
from fleet.models import Device, Event, Release
for d in Device.objects.all():
    print("BENCH board   %s  %s" % (d.serial, d.get_status_display()))
for r in Release.objects.order_by("version"):
    print("BENCH release %d  %s  %d bytes" % (
        r.version, "published" if r.published else "held", r.size))
for e in Event.objects.order_by("-id")[:8]:
    print("BENCH event   %s" % e)
print("BENCH end")
"""

    print("\n".join(on_server(code)[:-1]))


def main(argv):
    if len(argv) == 3 and argv[1] == "enroll":
        enroll(argv[2])
    elif len(argv) in (3, 4) and argv[1] in ("release", "tamper"):
        path = argv[3] if len(argv) == 4 else os.path.join(HERE,
                                                           "ecu_engine.bin")

        if not os.path.exists(path):
            sys.exit("no firmware image at " + path)

        release(int(argv[2]), path, argv[1] == "tamper")
    elif len(argv) == 3 and argv[1] == "revoke":
        revoke(argv[2])
    elif len(argv) == 2 and argv[1] == "status":
        status()
    else:
        sys.exit("usage: fleet_bench.py enroll SERIAL | release N [BIN] |"
                 " tamper N [BIN] | revoke SERIAL | status")


if __name__ == "__main__":
    main(sys.argv)
