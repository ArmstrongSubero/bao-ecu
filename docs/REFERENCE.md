# Bao ECU reference

The commands, numbers and tables for working with the project. The reasoning behind the design is in [Bao_ECU.pdf](Bao_ECU.pdf) and the wiring is in [WIRING.md](WIRING.md).

## Build and flash

Copy the contents of sdk_changes over the Dabao SDK folder, then copy each folder in firmware into the SDK's examples folder. Flash from the SDK folder with your own COM ports.

```
bao_flash run COM6 ecu_lcd_demo --persistent
bao_flash run COM5 ecu_engine --persistent
bao_flash run COM6 ecu_cluster --persistent
```

The first line is optional and only checks the screen on the cluster board. A board that already holds a persistent program takes a new one after you hold PROG, tap RESET and release PROG.

| Firmware folder | What it is |
|---|---|
| ecu_engine | The engine node |
| ecu_cluster | The cluster node with its screen |
| ecu_lcd_demo | The cluster screen on its own, with no CAN bus |
| can_demo | Sends a few test frames from the BIO CAN controller |
| can_listen | Prints every frame it receives and acknowledges |
| can_stress | Sends as fast as it can, for the arbitration and error tests |

## The panel

```
pip install PySide6
python panel/bao_panel.py
```

One USB serial adapter at 115200 baud serves both boards. Its TX goes to the engine's PB13 and its RX to the cluster's PB14. For service mode the RX wire moves to the engine's PB14, since the bridge has to hear the engine.

| Part of the panel | What it does |
|---|---|
| Sliders and boxes | Road speed, engine speed, mileage, doors, brake, parking brake, seatbelt and the check engine flag |
| Drive | A 40 second trip from a parked car up to 110 km/h and back to parked |
| Dials and lamps | What the cluster reports, so a needle moves only after the value has crossed the bus |
| Fault buttons | Stray read of the key vault page, overwrite the stack canary, flip a bit in the self test state, restart the engine |
| Keys row | Pair with the cluster and forget the pairing, both accepted only when parked |
| Fleet row | Enroll, Update the car, and the single steps Service mode, Check and Leave service mode |

The serial commands are for the demo and carry no authentication.

## The fleet server

Run these once in the server folder, on a PC with Docker.

```
pip install -r requirements.txt
python setup_local.py
docker compose up -d --build
docker compose exec web python manage.py createsuperuser
```

The setup script makes the certificates, the release signing key, the .env file and the engine's fleet_config.h for a server named localhost. Give it the SDK folder and it writes that header into the SDK as well.

```
python setup_local.py C:\Dabao-SDK
```

Build and flash the engine after that. The admin is at https://localhost/admin/. When ports 80 and 443 of the PC are taken, start with the second compose file and the admin moves to https://localhost:8444/admin/.

```
docker compose -f docker-compose.local.yml up -d --build
```

The bench jobs are one command each, with a copy of the engine's build/ecu_engine.bin in the server folder. The Enroll button in the panel runs the first one for you.

```
python fleet_bench.py enroll SERIAL
python fleet_bench.py release 2
python fleet_bench.py tamper 3
python fleet_bench.py revoke SERIAL
python fleet_bench.py status
```

The release command signs the image as that release number, uploads it and publishes it. The tamper command does the same and then changes one byte on the server.

## Frames on the bus

| Identifier | Frame | Period | Notes |
|---|---|---|---|
| 0x0AA | Wheel speeds | 10 ms | Vehicle frame |
| 0x0B4 | Road speed | 10 ms | Vehicle frame with checksum |
| 0x1C4 | Engine speed | 10 ms | Vehicle frame with checksum |
| 0x1D3 | Brake | 100 ms | Vehicle frame with checksum |
| 0x610 | Dash speed | 100 ms | Vehicle frame |
| 0x611 | Odometer | 500 ms | Vehicle frame |
| 0x620 | Doors, handbrake, seatbelt | 500 ms | Vehicle frame |
| 0x3A0 | Engine status | 100 ms | Counter and AES CMAC |
| 0x3A1 | Sync | On request | The engine's answer to an ask, at most once every 100 ms |
| 0x3A2 | Ask | On request | Sent by the cluster with a number from its TRNG |
| 0x3A3 | Group MAC | 100 ms | AES CMAC over the seven vehicle frames, sent after each status frame |
| 0x3A4 | Key messages from the engine | During agreement | Pairing and key agreement |
| 0x3A5 | Key messages from the cluster | During agreement | Pairing and key agreement |

## Records in RRAM

| Address | Record |
|---|---|
| 0x603C0000 | Board certificate from the fleet |
| 0x603C1000 | Staged release |
| 0x603C8000 | Trip number, the top half of the status counter |
| 0x603C9000 | Request for service mode |
| 0x603CA000 | Pairing record |
| 0x603D9000 | Key vault page, hidden from the application by the MMU |

## Self test codes

| Code | Test | What it checks |
|---|---|---|
| 0x101 | CPU registers | Every register against four patterns |
| 0x102 | Program counter | Three probes at three places in the image |
| 0x103 | RAM | March C over one 256 byte block per pass, saved and restored |
| 0x104 | Program memory | CRC32 of the image, 1024 bytes per pass |
| 0x106 | Clock | Main clock against the RTC oscillator, limits of 40 percent either way |
| 0x10B | Stack | Four canary words at the bottom of the main stack |
| 0x10E | Control flow | Every test entered and left once per pass |
| 0x10F | Test state | The state of the tests kept twice, the copy inverted |

A failed test puts the engine in its safe state, where it stops the vehicle frames and keeps sending the authenticated status frame with the code until a power cycle. A board that trips 0x106 with a healthy clock can be built in calibration mode, which records the measured value and checks nothing.

```
BAO_OPT="-Os -DCLASSB_CLOCK_EXPECTED_MS=0"
```

## Tests in the emulator

Every test takes the SDK folder as its first argument and needs the xPack toolchain on the PATH. Most of them time the bus from power up, so they need the cluster built without its screen.

```
BAO_OPT="-Os -DCLUSTER_NO_LCD"
python tests/test_key.py C:\Dabao-SDK
```

The service mode test starts the fleet server itself and takes the server folder as a second argument. Set it up once, then build the engine with the fleet_config.h that lands in tests/srv.

```
pip install Django cryptography gunicorn whitenoise
python tests/fleet_env.py setup server
python tests/test_service.py C:\Dabao-SDK server
```

| Test | What it shows |
|---|---|
| test_two.py | Two emulated Dabaos on one bus with every frame acknowledged |
| test_can.py | Lost arbitration with two nodes sending at once, and the error flag after a corrupted frame |
| test_key.py | Two blank boards pair, agree a key, and agree a new one after each restart |
| test_key_attack.py | Replayed, made up and all zero key messages, and pairing by a stranger |
| test_key_return.py | The engine goes away and comes back with one agreement |
| test_key_jumper.py | The cluster's unpair jumper |
| test_ecu.py | Speed, engine speed and odometer values, a forged and a replayed frame refused, power cycles of both nodes |
| test_forge.py | Forged vehicle frames refused by the group MAC |
| test_fault.py | A read of the key vault page ends in a page fault and a watchdog restart |
| test_classb.py | A clean run, then a damaged canary, test state and program image |
| test_service.py | Enrollment, a staged signed release, a tampered release and a revoked board refused |
| test_panel.py | The panel's commands on the engine's serial line |
| test_display.py and its two variants | The cluster's screen, written out as PNG pictures |
| fuzz_key.py, fuzz_can.py, fuzz_panel.py | Random key traffic, bus frames and serial bytes while the boards drive |
| fuzz_service.py, fuzz_bridge.py | A hostile bridge against the engine, and a hostile board against the PC bridge |
