# fleet_env.py: a Bao Fleet server on this machine for the emulator tests
#
# Copyright (c) 2026 Armstrong Subero
# SPDX-License-Identifier: Apache-2.0

import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
WORK = os.path.join(HERE, "srv")
CA = os.path.join(WORK, "ca")
DB = os.path.join(WORK, "db.sqlite3")
PORT = 18444
UP = 18000
SECRET = "emulator test proxy secret"

def environ(project):
    env = dict(os.environ)

    env.update({"DJANGO_SETTINGS_MODULE": "fleet_server.settings", "DJANGO_DEBUG": "1",
                "FLEET_CA_DIR": CA, "FLEET_MEDIA_DIR": os.path.join(WORK, "media"),
                "FLEET_PROXY_SECRET": SECRET, "POSTGRES_HOST": "", "FLEET_TEST_DB": DB,
                "FLEET_RELEASE_PUBKEY": open(os.path.join(WORK, "release.pub")).read().strip()})

    return env


def django(project):
    os.environ.update(environ(project))
    sys.path.insert(0, project)
    sys.path.insert(0, os.path.join(project, "tools"))

    import django as dj
    import fleet_server.settings as fs

    fs.DATABASES["default"]["NAME"] = DB

    dj.setup()


def setup(project):
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    os.makedirs(WORK, exist_ok=True)

    if not os.path.exists(CA):
        subprocess.check_call([sys.executable, "tools/fleet_ca.py", "all", CA, "localhost"], cwd=project)

    keyfile = os.path.join(WORK, "release.key")

    if not os.path.exists(keyfile):
        key = Ed25519PrivateKey.generate()

        open(keyfile, "wb").write(key.private_bytes(
            serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))

        pub = key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)

        open(os.path.join(WORK, "release.pub"), "w").write(pub.hex())

    if os.path.exists(DB):
        os.remove(DB)

    django(project)

    from django.core.management import call_command

    call_command("migrate", verbosity=0)

    pub = open(os.path.join(WORK, "release.pub")).read().strip()

    out = subprocess.check_output([sys.executable, "tools/device_config.py", CA, "localhost",
                                   str(PORT), pub, "1"], cwd=project)

    open(os.path.join(WORK, "fleet_config.h"), "wb").write(out)
    print("made", WORK)


def release_key():
    from cryptography.hazmat.primitives import serialization

    return serialization.load_pem_private_key(open(os.path.join(WORK, "release.key"), "rb").read(), None)


def start(project):
    env = environ(project)
    wrap = os.path.join(WORK, "emu_wsgi.py")

    open(wrap, "w").write("import fleet_server.settings as fs\n"
                          "fs.DATABASES['default']['NAME'] = %r\n"
                          "from fleet_server.wsgi import application\n" % DB)

    gun = subprocess.Popen([sys.executable, "-m", "gunicorn", "--chdir", project, "--pythonpath",
                            "%s,%s" % (WORK, project), "-b", "127.0.0.1:%d" % UP, "-w", "2",
                            "emu_wsgi:application"], env=env, stdout=subprocess.DEVNULL,
                           stderr=open(os.path.join(WORK, "gunicorn.log"), "w"))

    proxy = subprocess.Popen([sys.executable, os.path.join(HERE, "tls_proxy.py"), CA, str(PORT),
                              str(UP), SECRET], stderr=open(os.path.join(WORK, "proxy.log"), "w"))

    time.sleep(2.5)

    return gun, proxy


if __name__ == "__main__":
    if sys.argv[1] == "setup":
        setup(sys.argv[2])
