# Wiring

![Hardware of the bench](img/fig_hw.png)

All grounds are joined: both Dabao boards, both transceiver boards, the
serial adapter, the screen and the tracker's supply.

## Each Dabao to its SN65HVD230 board

The same on the engine board and on the cluster board.

| Dabao | Transceiver board |
|---|---|
| PB4 | CTX |
| PB5 | CRX |
| 3V3 | 3V3 |
| GND | GND |

## CAN bus

| Signal | Connects |
|---|---|
| CANH | CANH of both transceiver boards, CAN1H of the tracker |
| CANL | CANL of both transceiver boards, CAN1L of the tracker |

The bus needs 120 ohm between CANH and CANL at each end. Many
SN65HVD230 boards carry that resistor already.

## Teltonika FMC150

| Tracker socket, 2x6 | Goes to |
|---|---|
| pin 12, CAN1H | CANH |
| pin 6, CAN1L | CANL |
| pin 1, supply | + of a 10 to 30 V supply, 15 V on the bench |
| pin 7, GND | supply ground, joined to the Dabao ground |

The FMC150 comes in two variants with different pinouts. Check the
label and Teltonika's page for the unit in hand before powering it.
Vehicle file loaded in the tracker: Corolla mk11 (ZRE181), 2013 to 2018.

## USB serial adapter, one for both boards

| Adapter | Goes to |
|---|---|
| TX | engine PB13 |
| RX | cluster PB14 |
| GND | board ground |

115200 baud. The PC panel sends commands to the engine and shows the
cluster's console.

## Screen on the cluster board

ST7796S, 4 inch, 480x320, SPI.

| Screen | Cluster board |
|---|---|
| SCK | PC0 |
| MOSI (SDI) | PC1 |
| CS | PC3 |
| RS (DC) | PB2 |
| RST | PB3 |
| VCC and BLK | 3V3 |
| GND | GND |

## Optional inputs on the engine board

The PC panel replaces these. Each switch goes to ground.

| Engine board | Input |
|---|---|
| PC9 | wiper of a pot, 0.3 to 1.0 V, road speed |
| PB1 | door |
| PB2 | brake |
| PB3 | check engine |
| PB11 | stray read of the key vault page |
| PB12 | overwrites the stack canary, for the self test demo |

PB12 on the cluster board, held to ground at power up, erases the
cluster's pairing. Leave it open otherwise.

For service mode the adapter's RX wire moves from the cluster's PB14 to
the engine's PB14, so the PC can answer the engine's bridge frames. The
TX wire stays on the engine's PB13.
