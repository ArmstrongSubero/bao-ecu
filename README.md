# Bao ECU

An open car ECU on the Baochip 1x and the Dabao board.

Armstrong Subero, Dabao Open Hardware Hackathon, December 2026, Apache License 2.0

![The bench with the engine ECU, the cluster ECU, the screen and the CAN tracker](docs/img/bench_labelled.png)

Bao ECU a Dabao board into an ECU. For this project we turn two Dabao boards into the engine ECU and the instrument cluster of a car. They talk over a physical CAN bus at 500 kbit/s, and a stock Teltonika FMC150 Advanced 4G LTE Cat 1 GPS tracker which has an integrated CAN data processor on the same bus reads it with its unmodified Toyota Corolla OEM vehicle file.

The Baochip 1x has no native CAN controller, so the controller is software on two of its BIO cores. They handle bit timing, framing, bit stuffing, CRC, acknowledgement, arbitration and error flags, which leaves the main processor to the application, its security and its self tests.

The full write up with timing diagrams, waveforms and screenshots is in [docs/Bao_ECU.pdf](docs/Bao_ECU.pdf).

## What works

* Two Dabao boards on a 500 kbit/s Classical CAN bus through SN65HVD230 transceivers.
* A 480 by 320 instrument cluster drawn from the frames it receives.
* A stock FMC150 reading road speed, engine speed, mileage, doors, handbrake and seatbelt.
* Pairing of the two boards, then a signed key agreement that gives a fresh frame key at every start.
* Authenticated status and vehicle data with replay protection.
* Self tests in every 10 ms pass and a latched safe state when one fails.
* A device key in a vault page that the MMU hides from the application.
* Enrollment with a fleet server over mutual TLS, then download, verification and staging of a signed release.
* A PC panel that drives the car and shows every feature above.

Installing a staged release on the board is not written yet. This is a bench demonstrator and does not control an engine.

[![Bao ECU demo video](https://img.youtube.com/vi/8prY95YsgJU/hqdefault.jpg)](https://www.youtube.com/watch?v=8prY95YsgJU)

[Watch the demo: Bao ECU, Dabao Open Hardware Hackathon entry](https://www.youtube.com/watch?v=8prY95YsgJU)

## Parts that stand on their own

| Part        | What it is                                                                               | Status                                                          |
| ----------- | ---------------------------------------------------------------------------------------- | --------------------------------------------------------------- |
| BaoCAN      | Classical CAN controller on two BIO cores, 11 bit identifiers                            | New                                                             |
| Bao Class B | Self tests for the Baochip 1x in the style of IEC 60730 Class B                          | New                                                             |
| Bao Fleet   | Enrollment, certificates and signed firmware releases                                    | New                                                             |
| BaoEmu      | Baochip emulator with a CAN bus model accurate to the bit, fault injection and ECU tests | Existing emulator, CAN model and ECU tests added for this entry |

## How it fits together

![Roles and trust boundaries](docs/img/fig_system.png)

The engine makes the vehicle signals, runs the self tests and authenticates what it sends. The cluster checks the authentication frames and shows only the values that pass. The tracker reads the seven standard vehicle frames and ignores the extra authentication frames, so it needs no change.

In service mode the PC panel becomes a bridge from the serial line to the network. The TLS session ends on the Baochip and not on the PC, and the release signing key stays on the maker's PC, away from the server.

## The CAN controller

BIO core 0 transmits with a program of 92 instructions and core 1 receives with one of 161. The BIO quantum sets the bit timing, the sample point sits at 75 percent of the bit, and the main processor exchanges whole frames with the cores through the BIO FIFOs.

In a two second emulator run with two nodes sending at once, 2291 frames were acknowledged and the lower priority node lost arbitration 392 times and repeated each frame. Lost arbitration and repeated frames were seen on the boards as well.

The controller handles 11 bit identifiers only, has no CAN FD, does not resynchronise inside a frame and has not been through formal conformance testing.

## What the chip contributes

| Part of the chip | Job in Bao ECU                                               |
| ---------------- | ------------------------------------------------------------ |
| BIO              | CAN transmit and receive                                     |
| MMU              | Application sandbox and the fence around the private key     |
| AES              | CMAC over status and vehicle data                            |
| SHA              | Transcript hash, key derivation and firmware hash            |
| PKE              | P256 signatures, X25519 key agreement, Ed25519 release check |
| TRNG             | Device keys and fresh key agreement values                   |
| RRAM             | Device records, pairing, trip counter and the staged release |
| RTC              | Second clock source for the clock test                       |
| Watchdog         | Recovery from a hang                                         |
| SPI with UDMA    | The cluster's screen                                         |

## Communication stack

The firmware uses a layered stack with AUTOSAR style names (Com, PduR, SecOC, KeyM, CanIf and Can). Signals, frame layouts, periods and checksums live in one shared configuration header, so the application sets and reads signals and never packs a frame by hand. It is an experimental stack and makes no claim of AUTOSAR compliance.

## Security

Each board makes a P256 device key with the hardware TRNG. The private key sits in an RRAM page that is not mapped into the application, and machine mode services sign with it without ever handing it over.

At every start the paired boards run a signed X25519 exchange and derive an AES CMAC key that is kept in RAM, so the key is in neither the source nor the firmware image. Separate frames carry a counter and the CMACs, one of them a group CMAC over the seven vehicle frames.

A compromised application could still ask for signatures while it runs and could read the current frame key. The vault protects the long term private key from the application. It makes no claim against physical attack or against compromised machine mode code.

## Self tests

Bao Class B was written for this chip. It checks the CPU registers, the program counter, RAM with a sliced March C test, program memory with a running CRC32, stack canaries, the clock against the RTC oscillator, its own state and the order of the pass, and it feeds the watchdog only after a good pass.

On a fault the engine stops sending vehicle frames, keeps reporting the fault in authenticated status frames, and the cluster shows the safe state until the engine restarts. The panel can overwrite a stack canary or flip a bit of the test state on the board to show this. The tests are experimental and do not establish IEC 60730 or ISO 26262 compliance.

## Bao Fleet

Bao Fleet is a Django application behind nginx, run with Docker Compose. It enrolls boards, issues their certificates, publishes releases, and records status and events.

The engine enters service mode only when the car is stopped with the handbrake on. A release is signed offline with Ed25519, and the board downloads it over mutual TLS, checks its SHA256 hash and signature, and marks it staged in RRAM only when both pass.

## Build and run

You need the Dabao SDK, two Dabao boards, two SN65HVD230 transceiver boards, an ST7796S 480 by 320 SPI screen and one USB serial adapter. The FMC150 is optional. The wiring is in [docs/WIRING.md](docs/WIRING.md).

Copy the contents of sdk_changes over the Dabao SDK folder, copy each folder in firmware into the SDK's examples folder, then flash from the SDK folder with your own COM ports.

```
bao_flash run COM5 ecu_engine --persistent
bao_flash run COM6 ecu_cluster --persistent
```

A board that already holds a persistent program takes a new one after you hold PROG, tap RESET and release PROG.

Start the panel from this folder.

```
pip install PySide6
python panel/bao_panel.py
```

Driving, the self tests and the key agreement need no server. For service mode, start the server from the server folder, then build and flash the engine again so that it carries the fleet configuration the setup script wrote.

```
pip install -r requirements.txt
python setup_local.py
docker compose up -d --build
docker compose exec web python manage.py createsuperuser
```

[docs/REFERENCE.md](docs/REFERENCE.md) has every command.

## Evidence

| Shown                                                | Dabao boards | Emulator     |
| ---------------------------------------------------- | ------------ | ------------ |
| BIO CAN controller through the transceivers          | Yes          | Yes          |
| Tracker reading the car                              | Yes          | Not modelled |
| Lost arbitration and repeated frames                 | Yes          | Yes          |
| Pairing and key agreement at each start              | Yes          | Yes          |
| Authenticated status, back in step after a restart   | Yes          | Yes          |
| Safe state from two injected faults                  | Yes          | Yes          |
| Cluster screen driven from the bus                   | Yes          | Yes          |
| Service mode, enrollment and a staged signed release | Yes          | Yes          |
| Forged and replayed frames refused                   | Not shown    | Yes          |

With the stock Corolla vehicle file the FMC150 reported 180 km/h, 7087 rpm and 48220 km of mileage, along with doors, handbrake and seatbelt. It read engine speed about 0.2 percent low and its foot brake field stayed empty.

BaoEmu runs the same binaries as the boards, BIO programs included, on a bus model that steps every 100 ns. The tests in the tests folder pass 85 of 85 checks across pairing, attacks on the key agreement, fuzzing of the key manager and the bus, restart of the engine, service mode and a hostile network bridge.

## Limits

* Forged and replayed frames are refused in the emulator, and nothing on the bench sends one yet.
* The tracker reads unauthenticated vehicle frames, since only the two Dabao boards understand the authentication.
* The first pairing trusts whatever board is on the bus, and the panel's serial commands are unauthenticated.
* The self tests do not run in service mode, and the CPU and RAM tests have never met a fault on a board.

Bao ECU is for bench work, teaching and development. It has not been qualified for a road vehicle or any safety critical use.

## Credits

* [Baochip](https://baochip.com/) and the Dabao board.
* [BIO: The Bao I/O Coprocessor](https://www.bunniestudios.com/blog/2026/bio-the-bao-i-o-coprocessor/) by bunnie, the design the CAN controller runs on.
* [opendbc](https://github.com/commaai/opendbc) for the car's signal definitions, MIT license.
* Teltonika for the FMC150 [FMC150 - 4G LTE Cat 1 Tracker With CAN Data Processor](https://www.teltonika-gps.com/products/trackers/can-data/fmc150)
* mbedTLS for TLS on the board.

More detail is in [CREDITS.md](CREDITS.md).

## License

Apache License, Version 2.0. Third party code and data keep their own licenses.
