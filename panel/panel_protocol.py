# panel_protocol.py: the bytes the PC panel sends to the Bao ECU engine node
#
# Copyright (c) 2026 Armstrong Subero
# SPDX-License-Identifier: Apache-2.0
#
# Every command is one byte followed by the same byte inverted.

SPEED_MAX = 180
RPM_MAX = 8000
ODOMETER_MAX = 999999

DOOR_FL = 0x01
DOOR_FR = 0x02
DOOR_RR = 0x04
DOOR_RL = 0x08

BODY_BRAKE = 0x01
BODY_PARKING = 0x02
BODY_SEATBELT = 0x04
BODY_CHECK = 0x08

LOCAL = 0xE0
STRAY_READ = 0xE1
STACK_CANARY = 0xE2
RESTART = 0xE3
STATE_BIT = 0xE4
SERVICE = 0xE5
PAIR = 0xE6
FORGET = 0xE7
RPM_AUTO = 0xF0


def pair(byte):
    return bytes([byte, byte ^ 0xFF])


def speed(kmh):
    kmh = max(0, min(SPEED_MAX, int(kmh)))

    return pair(kmh + 1)


def doors(bits):
    return pair(0xC0 | (bits & 0x0F))


def body(bits):
    return pair(0xD0 | (bits & 0x0F))


def action(code):
    return pair(code)


def frame(data):
    check = 0

    for b in data:
        check ^= b

    return bytes(data) + bytes([check ^ 0xFF])


def rpm(value):
    value = max(0, min(RPM_MAX, int(value)))

    return frame([0xF1, value >> 8, value & 0xFF])


def rpm_auto():
    return pair(RPM_AUTO)


def odometer(km):
    km = max(0, min(ODOMETER_MAX, int(km)))

    return frame([0xF2, (km >> 16) & 0xFF, (km >> 8) & 0xFF, km & 0xFF])


def rpm_from_speed(kmh):
    return 800 + int(kmh) * 35
