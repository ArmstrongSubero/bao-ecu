# Bao Fleet

An open source server for a fleet of Dabao (Baochip-1x) boards, by Armstrong Subero. It gives every board its own certificate, lets you sign releases on your own machine and hand them out, and shows you which board runs which release. It plays the part Microchip's Trust Platform and keySTREAM play for the ECC608: identity, in field provisioning and authenticated updates, on a server you run yourself.

The board side is in the Dabao SDK: `src/mmu/bao_keyvault.c` (the device key, kept in machine mode), `src/fleet/` (the client and the mbedTLS port) and `examples/fleet_client`.

## How the pieces fit

| Piece | Where it lives | What it holds |
|---|---|---|
| Root CA key | your own machine, offline | signs the intermediate only |
| Release signing key | your own machine, offline | signs every firmware release |
| Intermediate CA key | the server | signs board certificates at enrollment |
| Board private key | the board's key vault | never leaves machine mode |

The server never holds a key that can make a board accept firmware. A board checks each release's Ed25519 signature against the public key built into its firmware. Someone who takes over the server can refuse service and see fleet data, but cannot push firmware a board will take.

Ports:

* 443 serves the admin.
* 8443 serves boards only. Mutual TLS with the fleet CA's certificate is required, and only `/device/v1/` answers there.

## Run it on your PC

```
pip install -r requirements.txt
python tools/fleet_ca.py all ca localhost
python manage.py migrate
python manage.py createsuperuser
python manage.py runserver
```

The admin is at http://127.0.0.1:8000/admin/. The device port needs nginx in front, as in the container. `python tools/e2e_test.py` starts gunicorn and nginx and runs simulated boards through every case (20 checks).

## Put it on the Linode

On your own machine:

```
python tools/fleet_ca.py root fleetca
python tools/fleet_ca.py intermediate fleetca
python tools/fleet_ca.py server fleetca fleet.rvembedded.com
python tools/sign_release.py keygen release.key
docker compose build
docker compose push
```

Keep `fleetca/root.key` and `release.key` off the server, backed up somewhere safe. Losing `release.key` means no board can be updated again. Leaking it means anyone can sign firmware your boards accept.

The server folder holds:

```
docker-compose.yml
.env                      from .env.example, with the FLEET_RELEASE_PUBKEY keygen printed
ca/intermediate.key
ca/intermediate.crt
ca/root.crt
ca/client_ca.crt
ca/device.key
ca/device.crt
certs/admin.crt           a Let's Encrypt certificate for the admin, or a copy of ca/device.crt
certs/admin.key
```

Then run:

```
docker compose pull
docker compose up -d
docker compose exec web python manage.py createsuperuser
```

Open ports 80, 443 and 8443 on the Linode firewall.

## Enrolling a board at the bench

1. Flash the `fleet_client` example. It makes its key on first boot and prints `serial` and 16 hex digits.
2. In the admin, add a Device with that serial and run "Open enrollment and show a one time code". You can also run `docker compose exec web python manage.py fleet_enroll SERIAL`.
3. Type `enroll CODE` on the board's console. The code works once and lasts 24 hours.

The board sends its public key, a signature made with the key and an HMAC made from the code. The server checks all three before it issues a certificate for that key.

## Releasing firmware

1. Build with `FLEET_RUNNING_VERSION` set to the new number in `fleet_config.h`.
2. Sign it with `python tools/sign_release.py sign release.key N build/fleet_client.bin app_vN.baou`.
3. Upload it under Releases in the admin. The server refuses an image whose signature does not match `FLEET_RELEASE_PUBKEY`.
4. Tick Published.

Each board picks up the newest published release that is higher than the one it runs. It downloads the release to its staging slot, checks the hash and the Ed25519 signature, and reports back in its heartbeat. Attach a CycloneDX SBOM to each release, so you can feed it to Dependency-Track and see when a component gets a CVE.

## Files

```
fleet/             models, admin, device API, certificate issuing
fleet_server/      Django settings
deploy/            web start script, nginx image and template
tools/fleet_ca.py          root, intermediate and server certificates
tools/sign_release.py      release signing key and signed images
tools/device_config.py     fleet_config.h for the board
tools/sim_device.py        a board in Python, for testing a server
tools/e2e_test.py          end to end test with gunicorn and nginx
```

## What is not done yet

* Installing a staged release into the program region. The board stages and checks a release but does not run it yet. That step needs a copier running from SRAM, and it needs testing on a board.
* Certificate dates are not checked on the board, because it has no clock. The chain to the fleet root is checked.
* There is no ESP32-C3 bridge firmware yet. The frame format is in `src/fleet/fleet_link.h` of the SDK, and `tools/fleet_bridge_emu.py` does the same job for baoemu.
