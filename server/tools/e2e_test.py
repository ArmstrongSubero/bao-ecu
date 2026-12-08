#!/usr/bin/env python3
"""
e2e_test.py: end to end test of a Bao Fleet server on this machine

Copyright (c) 2026 Armstrong Subero
SPDX-License-Identifier: Apache-2.0

Starts the Django server with gunicorn and nginx with the same proxy
template the container uses, then runs simulated devices through
enrollment, updates, refusals and revocation. Uses a scratch folder and
its own database, CA and release key.

  python tools/e2e_test.py

Needs: nginx on the PATH, pip install django cryptography gunicorn
"""

import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import urllib.request
import ssl

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

sys.path.insert(0, os.path.join(ROOT, "tools"))

PASS = []
FAIL = []


def check(name, ok, got=""):
    (PASS if ok else FAIL).append(name)
    print(("PASS  " if ok else "FAIL  ") + name + ("" if ok else "   got: %r" % (got,)))


def main():
    work = tempfile.mkdtemp(prefix="fleet_e2e_")
    ca_dir = os.path.join(work, "ca")
    env = dict(os.environ)

    env.update({
        "DJANGO_SETTINGS_MODULE": "fleet_server.settings",
        "DJANGO_DEBUG": "1",
        "FLEET_CA_DIR": ca_dir,
        "FLEET_MEDIA_DIR": os.path.join(work, "media"),
        "FLEET_PROXY_SECRET": "e2e proxy secret",
        "POSTGRES_HOST": "",
    })

    db = os.path.join(work, "db.sqlite3")
    env["FLEET_TEST_DB"] = db

    subprocess.check_call([sys.executable, "tools/fleet_ca.py", "all", ca_dir, "localhost"], cwd=ROOT)

    import sign_release
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from cryptography.hazmat.primitives import serialization

    rel_key = Ed25519PrivateKey.generate()
    bad_key = Ed25519PrivateKey.generate()

    pub_hex = rel_key.public_key().public_bytes(serialization.Encoding.Raw,
                                                serialization.PublicFormat.Raw).hex()

    env["FLEET_RELEASE_PUBKEY"] = pub_hex

    os.environ.update(env)

    # Point the settings at the scratch database before Django loads.
    import django
    from django.conf import settings

    sys.path.insert(0, ROOT)

    import fleet_server.settings as fs

    fs.DATABASES["default"]["NAME"] = db

    django.setup()

    from django.core.management import call_command

    call_command("migrate", verbosity=0)

    # gunicorn reads the same scratch database through this wrapper module.
    wrap = os.path.join(work, "e2e_wsgi.py")

    with open(wrap, "w") as f:
        f.write("import fleet_server.settings as fs\n"
                "fs.DATABASES['default']['NAME'] = %r\n"
                "from fleet_server.wsgi import application\n" % db)

    gun = subprocess.Popen([sys.executable, "-m", "gunicorn", "--chdir", ROOT,
                            "--pythonpath", "%s,%s" % (work, ROOT), "-b", "127.0.0.1:18000",
                            "-w", "2", "e2e_wsgi:application"], env=env,
                           stdout=subprocess.DEVNULL, stderr=open(os.path.join(work, "gunicorn.log"), "w"))

    certs = os.path.join(work, "certs")

    os.makedirs(certs)
    shutil.copy(os.path.join(ca_dir, "device.crt"), os.path.join(certs, "admin.crt"))
    shutil.copy(os.path.join(ca_dir, "device.key"), os.path.join(certs, "admin.key"))

    with open(os.path.join(ROOT, "deploy/proxy/fleet.conf.template")) as f:
        conf = f.read()

    conf = (conf.replace("${FLEET_UPSTREAM}", "127.0.0.1:18000")
                .replace("${FLEET_PROXY_SECRET}", env["FLEET_PROXY_SECRET"])
                .replace("/etc/fleet/certs", certs).replace("/etc/fleet/ca", ca_dir)
                .replace("listen 80;", "listen 18080;").replace("listen 443 ssl;", "listen 18443 ssl;")
                .replace("listen 8443 ssl;", "listen 18444 ssl;"))

    nginx_conf = os.path.join(work, "nginx.conf")

    with open(nginx_conf, "w") as f:
        f.write("worker_processes 1;\npid %s/nginx.pid;\nerror_log %s/nginx_error.log;\n"
                "events {}\nhttp {\naccess_log %s/nginx_access.log;\n%s\n}\n"
                % (work, work, work, conf))

    subprocess.check_call(["nginx", "-c", nginx_conf, "-p", work])
    time.sleep(1.5)

    os.environ["FLEET_PORT"] = "18444"
    os.environ["FLEET_ROOT"] = os.path.join(ca_dir, "root.crt")

    import importlib
    import sim_device

    importlib.reload(sim_device)

    from fleet.models import Device, Release, Event
    from fleet.admin import ReleaseForm
    from django.core.files.uploadedfile import SimpleUploadedFile

    def enroll_code(serial):
        from io import StringIO

        out = StringIO()

        call_command("fleet_enroll", serial, stdout=out)

        return out.getvalue().strip()

    def upload(version, key, published=True):
        data = sign_release.pack(key, version, b"firmware %d " % version * 200)

        form = ReleaseForm(data={"published": published, "notes": ""},
                           files={"image": SimpleUploadedFile("r%d.baou" % version, data)})

        if form.is_valid():
            form.save()

            return True, ""

        return False, form.errors.as_text()

    try:
        a = sim_device.Device(os.path.join(work, "dev_a"))
        b = sim_device.Device(os.path.join(work, "dev_b"))

        st, msg = a.enroll("AAAAAAAAAA")

        check("unknown board cannot enroll", st == 403, (st, msg))

        code = enroll_code(a.serial)
        st, msg = a.enroll("WRONGCODE2")

        check("wrong code refused", st == 403 and "wrong code" in msg, (st, msg))

        st, msg = b.enroll(code)

        check("another board cannot use the code", st == 403, (st, msg))

        st, msg = a.enroll(code)

        check("right code enrolls", st == 200, (st, msg))

        st, msg = a.enroll(code)

        check("code works only once", st == 403, (st, msg))

        res = a.check(pub_hex)

        check("no release yet, up to date", res.startswith("up to date at 1, heartbeat 200"), res)

        ok, err = upload(2, bad_key)

        check("release signed by another key refused at upload", not ok and "signature" in err, err)

        ok, err = upload(2, rel_key)

        check("release 2 uploads", ok, err)

        ok, err = upload(2, rel_key)

        check("same version twice refused", not ok, err)

        res = a.check(pub_hex)

        check("board installs release 2", res == "installed release 2, heartbeat 200", res)

        d = Device.objects.get(serial=a.serial)

        check("server sees board on release 2", d.firmware_version == 2, d.firmware_version)

        ok, err = upload(1, rel_key)
        res = a.check(pub_hex)

        check("older release not taken", res.startswith("up to date at 2"), res)

        upload(3, rel_key)

        r3 = Release.objects.get(version=3)
        path = r3.image.path

        with open(path, "r+b") as f:
            f.seek(40)
            f.write(b"X")

        res = a.check(pub_hex)

        check("damaged image refused", res == "download damaged", res)

        r3.sha256 = __import__("hashlib").sha256(open(path, "rb").read()).hexdigest()

        r3.save()

        res = a.check(pub_hex)

        check("tampered image with matching hash refused by signature", res == "bad signature, image refused", res)
        r3.delete()

        st, body = b.request("GET", "/device/v1/manifest", with_cert=False)

        check("no client certificate refused by nginx", st == 403, st)

        other = os.path.join(work, "other_ca")

        subprocess.check_call([sys.executable, "tools/fleet_ca.py", "all", other, "localhost"], cwd=ROOT)

        from cryptography import x509 as _x
        from cryptography.hazmat.primitives import hashes
        from cryptography.x509.oid import NameOID
        import datetime

        ikey = serialization.load_pem_private_key(open(os.path.join(other, "intermediate.key"), "rb").read(), None)
        icrt = _x.load_pem_x509_certificate(open(os.path.join(other, "intermediate.crt"), "rb").read())
        now = datetime.datetime.now(datetime.timezone.utc)

        forged = (_x.CertificateBuilder().subject_name(_x.Name([_x.NameAttribute(NameOID.COMMON_NAME, b.serial)]))
                  .issuer_name(icrt.subject).public_key(b.key.public_key())
                  .serial_number(_x.random_serial_number()).not_valid_before(now)
                  .not_valid_after(now + datetime.timedelta(days=1)).sign(ikey, hashes.SHA256()))

        with open(b.path("cert.pem"), "wb") as f:
            f.write(forged.public_bytes(serialization.Encoding.PEM))

        try:
            st, body = b.request("GET", "/device/v1/manifest")
        except Exception as e:
            st = "tls error"

        check("certificate from another CA refused", st in (400, 403, "tls error"), st)

        req = urllib.request.Request("http://127.0.0.1:18000/device/v1/manifest", headers={
            "X-Client-Verify": "SUCCESS",
            "X-Client-Cert": urllib.parse.quote(Device.objects.get(serial=a.serial).cert_pem)})

        try:
            st = urllib.request.urlopen(req).status
        except urllib.error.HTTPError as e:
            st = e.code

        check("forged headers without the proxy secret refused", st == 403, st)

        st, body = a.request("GET", "/admin/")

        check("admin not served on the device port", st == 404, st)

        Device.objects.filter(serial=a.serial).update(status=Device.REVOKED)

        res = a.check(pub_hex)

        check("revoked board refused", res.startswith("manifest refused 403"), res)

        kinds = set(Event.objects.values_list("kind", flat=True))

        check("audit log records events", {"enrolled", "refused", "download", "enroll refused"} <= kinds, kinds)
    finally:
        subprocess.call(["nginx", "-c", nginx_conf, "-p", work, "-s", "stop"])
        gun.send_signal(signal.SIGTERM)
        gun.wait()

    print("\n%d passed, %d failed" % (len(PASS), len(FAIL)))

    if FAIL:
        print("logs in", work)
    else:
        shutil.rmtree(work, ignore_errors=True)

    return 1 if FAIL else 0


if __name__ == "__main__":
    import urllib.parse
    import urllib.error

    sys.exit(main())
