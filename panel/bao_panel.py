# bao_panel.py: PC panel for the Bao ECU
#
# Copyright (c) 2026 Armstrong Subero
# SPDX-License-Identifier: Apache-2.0
#

import math
import os
import re
import sys
import time
from collections import deque

from PySide6.QtCore import (QIODevice, QPointF, QProcess, QProcessEnvironment,
                            QRectF, QSettings, Qt, QTimer, Signal)

from PySide6.QtGui import (QColor, QFont, QIntValidator, QPainter, QPen,
                           QPolygonF)

from PySide6.QtSerialPort import QSerialPort, QSerialPortInfo

from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QFileDialog,
                               QFrame,
                               QGridLayout, QHBoxLayout, QLabel, QLineEdit,
                               QPlainTextEdit, QPushButton, QSlider,
                               QVBoxLayout, QWidget)

import panel_protocol as proto
from fleet_bridge import Bridge

BYTE_GAP_MS = 20
REFRESH_MS = 500
DRIVE_STEP_MS = 100
NEEDLE_STEP_MS = 30
UPDATE_LIMIT_MS = 120000
TICKS = 80

INK = "#16181b"
MUTED = "#6b7075"
RULE = "#d7d7d3"
PAPER = "#f5f5f2"
GREEN = "#2f9e58"
YELLOW = "#d99a00"
RED = "#d93a26"
OFF = "#cfcfca"

STYLE = """
QWidget { background: %(paper)s; color: %(ink)s; font-size: 13px; }
QLabel#section { font-size: 15px; font-weight: 600; }
QLabel#muted { color: %(muted)s; font-size: 12px; }
QLabel#figure { font-size: 14px; font-weight: 600; }
QLabel#state { font-size: 18px; font-weight: 600; }
QLabel#odo { font-size: 18px; font-weight: 600; padding: 4px 0px; }
QFrame#rule { background: %(rule)s; }
QPushButton { background: white; border: 1px solid #c4c4bf;
              border-radius: 4px; padding: 7px 14px; }
QPushButton:hover { border-color: %(ink)s; }
QPushButton:pressed { background: #e9e9e5; }
QPushButton#primary { background: %(ink)s; color: white;
                      border-color: %(ink)s; }
QPushButton#primary:hover { background: #33373c; }
QComboBox, QLineEdit { background: white; color: %(ink)s;
                       border: 1px solid #c4c4bf; border-radius: 4px;
                       padding: 5px 8px;
                       selection-background-color: %(ink)s;
                       selection-color: white; }
QComboBox QAbstractItemView { background: white; }
QPlainTextEdit { background: white; border: 1px solid %(rule)s;
                 border-radius: 4px; color: #3a3d41; }
QSlider::groove:horizontal { height: 2px; background: #b9b9b4; }
QSlider::sub-page:horizontal { background: %(ink)s; }
QSlider::sub-page:horizontal:disabled { background: #b9b9b4; }
QSlider::handle:horizontal { background: white; width: 14px;
                             height: 14px; margin: -8px 0;
                             border: 2px solid %(ink)s;
                             border-radius: 9px; }
QSlider::handle:horizontal:disabled { border-color: #a9a9a4; }
QCheckBox { spacing: 8px; }
QCheckBox::indicator { width: 14px; height: 14px; background: white;
                       border: 1px solid #8d8d88; border-radius: 3px; }
QCheckBox::indicator:checked { background: %(ink)s;
                               border: 1px solid %(ink)s; }
""" % {"paper": PAPER, "ink": INK, "muted": MUTED, "rule": RULE}



def readable(line):
    """False for the burst of noise a board sends while it restarts."""

    plain = sum(1 for c in line if " " <= c <= "~")

    return plain * 10 >= len(line) * 8


TRIP = re.compile(r"in step with the engine, trip (\d+)")
FAILED = re.compile(r"SELF TEST FAILED, code (0x[0-9a-fA-F]+)")
CHECKED = re.compile(r"check (-?\d+): offered (\d+), staged (\d+)")

STATUS = re.compile(
    r"(\d+) km/h (\d+) rpm (\d+) km door (\d) brake (\d) lamp (\d) "
    r"(.+?) \| frames (\d+) refused (\d+) lost (\d+)")

# Scripted trip: (seconds from the start, km/h, doors, body)
BELT = proto.BODY_SEATBELT
PARK = proto.BODY_PARKING
BRAKE = proto.BODY_BRAKE

DRIVE = [
    (0.0, 0, proto.DOOR_FL, PARK | BELT),
    (2.0, 0, 0, PARK | BELT),
    (3.5, 0, 0, PARK),
    (5.0, 0, 0, 0),
    (11.0, 50, 0, 0),
    (15.0, 50, 0, 0),
    (23.0, 110, 0, 0),
    (28.0, 110, 0, 0),
    (28.1, 110, 0, BRAKE),
    (36.0, 0, 0, BRAKE),
    (37.5, 0, 0, PARK),
    (39.0, 0, 0, PARK | BELT),
    (40.5, 0, proto.DOOR_FL, PARK | BELT),
]


def drive_at(t):
    """Speed, doors and body bits of the scripted trip at t seconds."""

    prev = DRIVE[0]

    for step in DRIVE[1:]:
        if t < step[0]:
            span = step[0] - prev[0]
            part = (t - prev[0]) / span if span > 0 else 1.0
            kmh = prev[1] + (step[1] - prev[1]) * part

            return int(round(kmh)), prev[2], prev[3]

        prev = step

    return prev[1], prev[2], prev[3]


class Gauge(QWidget):
    """Dial. The lit ticks and the number are the value the cluster
    reports, the small amber triangle is the value the panel asked for."""

    def __init__(self, low, high, major, unit, scale=1, redline=None):
        super().__init__()

        self.low = low
        self.high = high
        self.major = major
        self.unit = unit
        self.scale = scale
        self.redline = redline
        self.target = low
        self.shown = float(low)
        self.asked = None
        self.live = False

        self.setMinimumSize(240, 240)

    def set_reported(self, value):
        self.target = max(self.low, min(self.high, value))
        self.live = True

    def set_asked(self, value):
        self.asked = value

        self.update()

    def step(self):
        gap = self.target - self.shown

        if abs(gap) > 0.01:
            self.shown += gap * 0.18

            self.update()

    def angle(self, value):
        value = max(self.low, min(self.high, value))
        part = (value - self.low) / float(self.high - self.low)

        return math.radians(225.0 - 270.0 * part)

    def at(self, centre, radius, angle):
        return QPointF(centre.x() + radius * math.cos(angle),
                       centre.y() - radius * math.sin(angle))

    def paintEvent(self, _):
        """Drawn like the cluster node's own screen: 80 ticks that light
        up to the value, the number inside, the same colours."""

        p = QPainter(self)

        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#000000"))
        p.drawRoundedRect(QRectF(self.rect()), 6, 6)

        k = min(self.width(), self.height()) / 250.0
        c = QPointF(self.width() / 2.0, self.height() / 2.0 + 8 * k)
        r_out, r_in, r_label = 96 * k, 82 * k, 111 * k
        span = float(self.high - self.low)
        lit = int((self.shown - self.low) * TICKS / span + 0.5)
        red_from = TICKS

        if self.redline is not None:
            red_from = int((self.redline - self.low) * TICKS / span)

        for i in range(TICKS):
            a = math.radians(225.0 - 270.0 * (i + 0.5) / TICKS)

            if i >= red_from:
                colour = "#e63a2c" if i < lit else "#5a1c17"
            else:
                colour = "#f4f4f4" if i < lit else "#34373c"

            p.setPen(QPen(QColor(colour), 2.5 * k, Qt.SolidLine, Qt.FlatCap))
            p.drawLine(self.at(c, r_in, a), self.at(c, r_out, a))

        font = QFont("Inter")

        font.setPixelSize(max(9, int(15 * k)))
        font.setWeight(QFont.Medium)
        p.setFont(font)
        p.setPen(QColor("#8c929a"))

        v = float(self.low)

        while v <= self.high + 0.001:
            spot = self.at(c, r_label, self.angle(v))

            p.drawText(QRectF(spot.x() - 24, spot.y() - 10, 48, 20),
                       Qt.AlignCenter, "%d" % round(v / self.scale))

            v += self.major

        p.drawText(QRectF(c.x() - r_in, c.y() + 24 * k, 2 * r_in, 20 * k),
                   Qt.AlignCenter, self.unit)

        if self.asked is not None:
            a = self.angle(self.asked)

            p.setPen(Qt.NoPen)
            p.setBrush(QColor("#f2a900"))

            p.drawPolygon(QPolygonF([self.at(c, r_in - 3 * k, a),
                                     self.at(c, r_in - 12 * k, a + 0.06),
                                     self.at(c, r_in - 12 * k, a - 0.06)]))

        font.setPixelSize(max(16, int(50 * k)))
        font.setWeight(QFont.Light)
        p.setFont(font)
        p.setPen(QColor("#f4f4f4" if self.live else "#34373c"))

        text = "%d" % round(self.shown) if self.live else "0"

        p.drawText(QRectF(c.x() - r_in, c.y() - 30 * k, 2 * r_in, 48 * k),
                   Qt.AlignCenter, text)


class Led(QWidget):
    def __init__(self, colour=GREEN):
        super().__init__()

        self.colour = colour
        self.on = False

        self.setFixedSize(14, 14)

    def set(self, on, colour=None):
        self.on = on

        if colour:
            self.colour = colour

        self.update()

    def paintEvent(self, _):
        p = QPainter(self)

        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(self.colour if self.on else OFF))
        p.drawEllipse(QRectF(2, 2, 10, 10))


class CarView(QWidget):
    """Top view of the car. A click on a door opens or closes it."""

    clicked = Signal(int)

    def __init__(self):
        super().__init__()

        self.doors = [False, False, False, False]
        self.parking = False
        self.belt_off = False

        self.setMinimumSize(200, 250)

    def frame(self):
        h = self.height() - 16.0
        w = min(self.width() - 90.0, h * 0.46)

        return QRectF((self.width() - w) / 2.0, 8.0, w, h)

    def door_rect(self, i):
        f = self.frame()
        front = i in (0, 1)
        left = i in (0, 3)
        y = f.top() + f.height() * (0.30 if front else 0.53)

        return QRectF(f.left() if left else f.right() - f.width() * 0.2,
                      y, f.width() * 0.2, f.height() * 0.21)

    def mousePressEvent(self, event):
        for i in range(4):
            if self.door_rect(i).adjusted(-34, -4, 34, 4).contains(
                    event.position()):
                self.clicked.emit(i)

    def paintEvent(self, _):
        p = QPainter(self)

        p.setRenderHint(QPainter.Antialiasing)

        f = self.frame()

        p.setPen(QPen(QColor(INK), 1.5))
        p.setBrush(QColor("white"))
        p.drawRoundedRect(f, f.width() * 0.30, f.width() * 0.34)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#e4e4df"))

        glass = QRectF(f.left() + f.width() * 0.16,
                       f.top() + f.height() * 0.19,
                       f.width() * 0.68, f.height() * 0.10)

        p.drawRoundedRect(glass, 6, 6)
        glass.moveTop(f.top() + f.height() * 0.79)
        glass.setHeight(f.height() * 0.07)
        p.drawRoundedRect(glass, 6, 6)

        for i in range(4):
            d = self.door_rect(i)
            left = i in (0, 3)
            x = d.left() if left else d.right()

            if self.doors[i]:
                out = -d.height() * 0.8 if left else d.height() * 0.8

                p.setPen(QPen(QColor(RED), 3, Qt.SolidLine, Qt.RoundCap))

                p.drawLine(QPointF(x, d.top()),
                           QPointF(x + out, d.top() + d.height() * 0.55))

                p.setPen(QPen(QColor("white"), 3))

                p.drawLine(QPointF(x, d.top() + 3),
                           QPointF(x, d.bottom() - 3))
            else:
                p.setPen(QPen(QColor(INK), 3, Qt.SolidLine, Qt.FlatCap))
                p.drawLine(QPointF(x, d.top()), QPointF(x, d.bottom()))

        seat = QRectF(f.left() + f.width() * 0.26,
                      f.top() + f.height() * 0.35,
                      f.width() * 0.20, f.height() * 0.12)

        p.setPen(Qt.NoPen)
        p.setBrush(QColor(RED if self.belt_off else "#b9b9b4"))
        p.drawRoundedRect(seat, 3, 3)

        font = QFont(self.font())

        font.setBold(True)
        p.setFont(font)
        p.setPen(QColor(RED if self.parking else "#d0d0cb"))

        p.drawText(QRectF(f.left(), f.top() + f.height() * 0.64,
                          f.width(), 20), Qt.AlignCenter, "(P)")


def lamp_row(text, colour):
    led = Led(colour)
    row = QHBoxLayout()

    row.setSpacing(6)
    row.addWidget(led)
    row.addWidget(QLabel(text))

    return led, row


def named(text, name):
    label = QLabel(text)

    label.setObjectName(name)

    return label


def rule(vertical=False):
    line = QFrame()

    line.setObjectName("rule")

    if vertical:
        line.setFixedWidth(1)
    else:
        line.setFixedHeight(1)

    return line


class Panel(QWidget):
    def __init__(self, port_name=None):
        super().__init__()
        self.setWindowTitle("Bao ECU panel")

        self.port = QSerialPort(self)

        self.port.readyRead.connect(self.on_read)

        self.queue = deque()
        self.sent = {}
        self.in_control = False
        self.since_refresh = 0
        self.rx_text = ""
        self.drive_t = None
        self.trip = None
        self.restarts = 0
        self.fail_code = ""
        self.hold_until = 0.0
        self.bridge = Bridge(self.port_write, self.on_text)
        self.update_step = ""
        self.update_result = ("", GREEN)
        self.update_timer = QTimer(self)

        self.update_timer.setSingleShot(True)
        self.update_timer.timeout.connect(self.update_gave_up)

        self.build()

        self.byte_timer = QTimer(self)

        self.byte_timer.timeout.connect(self.on_byte_tick)
        self.byte_timer.start(BYTE_GAP_MS)

        self.drive_timer = QTimer(self)

        self.drive_timer.timeout.connect(self.on_drive_tick)

        self.needle_timer = QTimer(self)

        self.needle_timer.timeout.connect(self.speed_gauge.step)
        self.needle_timer.timeout.connect(self.rpm_gauge.step)
        self.needle_timer.start(NEEDLE_STEP_MS)

        self.fill_ports()

        if port_name:
            self.ports.setCurrentText(port_name)
            self.toggle_port()

    def build(self):
        self.setStyleSheet(STYLE)

        mono = QFont("Consolas")

        mono.setStyleHint(QFont.Monospace)

        self.ports = QComboBox()

        self.ports.setEditable(True)
        self.ports.setMinimumWidth(150)

        self.open_button = QPushButton("Connect")

        self.open_button.clicked.connect(self.toggle_port)

        rescan = QPushButton("Rescan")

        rescan.clicked.connect(self.fill_ports)

        self.link = named("Not connected", "muted")
        self.state_led = Led()
        self.c_state = named("No data", "state")
        self.c_trip = named("Trip ...", "muted")
        self.c_restarts = named("Restarts seen 0", "muted")
        top = QHBoxLayout()

        top.addWidget(self.state_led)
        top.addWidget(self.c_state)
        top.addSpacing(14)
        top.addWidget(self.c_trip)
        top.addSpacing(8)
        top.addWidget(self.c_restarts)
        top.addStretch(1)
        top.addWidget(self.link)
        top.addWidget(self.ports)
        top.addWidget(rescan)
        top.addWidget(self.open_button)

        # Drivetrain
        self.speed_gauge = Gauge(0, 200, 20, "km/h")
        self.rpm_gauge = Gauge(0, 8000, 1000, "rpm", 1000, 6500)
        self.speed_gauge.major = 40

        self.speed_label = named("0 km/h", "figure")
        self.slider = QSlider(Qt.Horizontal)

        self.slider.setRange(0, proto.SPEED_MAX)
        self.slider.valueChanged.connect(self.on_control)

        self.rpm_label = named("800 rpm", "figure")
        self.rpm_auto = QCheckBox("Follow the road speed")

        self.rpm_auto.setChecked(True)
        self.rpm_auto.toggled.connect(self.on_control)

        self.rpm_slider = QSlider(Qt.Horizontal)

        self.rpm_slider.setRange(0, proto.RPM_MAX)
        self.rpm_slider.setSingleStep(50)
        self.rpm_slider.setPageStep(500)
        self.rpm_slider.setValue(800)
        self.rpm_slider.setEnabled(False)
        self.rpm_slider.valueChanged.connect(self.on_control)

        speed_col = QVBoxLayout()

        speed_col.addWidget(self.speed_gauge, 1)

        row = QHBoxLayout()

        row.addWidget(named("Road speed", "muted"))
        row.addStretch(1)
        row.addWidget(self.speed_label)
        speed_col.addLayout(row)
        speed_col.addWidget(self.slider)

        rpm_col = QVBoxLayout()

        rpm_col.addWidget(self.rpm_gauge, 1)

        row = QHBoxLayout()

        row.addWidget(named("Engine speed", "muted"))
        row.addSpacing(10)
        row.addWidget(self.rpm_auto)
        row.addStretch(1)
        row.addWidget(self.rpm_label)
        rpm_col.addLayout(row)
        rpm_col.addWidget(self.rpm_slider)

        gauges = QHBoxLayout()

        gauges.addLayout(speed_col)
        gauges.addSpacing(28)
        gauges.addLayout(rpm_col)

        self.c_odo = named("------ km", "odo")

        self.c_odo.setFont(mono)

        self.odo_box = QLineEdit("48213")

        self.odo_box.setValidator(QIntValidator(0, proto.ODOMETER_MAX, self))
        self.odo_box.setMaxLength(6)
        self.odo_box.setFixedWidth(110)
        self.odo_box.returnPressed.connect(self.send_odometer)

        odo_button = QPushButton("Set mileage")

        odo_button.clicked.connect(self.send_odometer)

        self.body_boxes = []

        for text in ("Brake pedal", "Parking brake", "Seatbelt unlatched",
                     "Check engine"):
            box = QCheckBox(text)

            box.toggled.connect(self.on_control)
            self.body_boxes.append(box)

        brake, parking, belt, check = self.body_boxes
        self.c_brake, brake_seen = lamp_row("Brake", RED)
        self.c_lamp, lamp_seen = lamp_row("Check engine", YELLOW)
        self.c_door, door_seen = lamp_row("Front left door open", RED)

        low = QHBoxLayout()

        low.addWidget(named("Odometer", "muted"))
        low.addWidget(self.c_odo)
        low.addSpacing(28)
        low.addWidget(named("Set to", "muted"))
        low.addWidget(self.odo_box)
        low.addWidget(named("km", "muted"))
        low.addWidget(odo_button)
        low.addStretch(1)

        pedals = QHBoxLayout()

        pedals.addWidget(brake)
        pedals.addSpacing(14)
        pedals.addWidget(check)
        pedals.addStretch(1)
        pedals.addWidget(named("Cluster sees", "muted"))
        pedals.addSpacing(6)
        pedals.addLayout(brake_seen)
        pedals.addSpacing(10)
        pedals.addLayout(lamp_seen)

        drivetrain = QVBoxLayout()

        drivetrain.addWidget(named("Drivetrain", "section"))
        drivetrain.addLayout(gauges, 1)
        drivetrain.addSpacing(10)
        drivetrain.addLayout(low)
        drivetrain.addSpacing(4)
        drivetrain.addLayout(pedals)

        # Body
        self.car = CarView()

        self.car.clicked.connect(self.on_car_click)

        self.door_boxes = []
        doors = QGridLayout()
        places = ((0, 0), (0, 1), (1, 1), (1, 0))
        names = ("Front left", "Front right", "Rear right", "Rear left")

        for text, (r, c) in zip(names, places):
            box = QCheckBox(text)

            box.toggled.connect(self.on_control)
            self.door_boxes.append(box)
            doors.addWidget(box, r, c)

        body = QVBoxLayout()

        body.addWidget(named("Body", "section"))
        body.addWidget(self.car, 1)
        body.addWidget(named("Open doors, or click the car", "muted"))
        body.addLayout(doors)
        body.addSpacing(8)
        body.addWidget(parking)
        body.addWidget(belt)
        body.addSpacing(8)

        row = QHBoxLayout()

        row.addWidget(named("Cluster sees", "muted"))
        row.addSpacing(6)
        row.addLayout(door_seen)
        row.addStretch(1)
        body.addLayout(row)

        sides = QHBoxLayout()

        sides.setSpacing(24)
        sides.addLayout(drivetrain, 5)
        sides.addWidget(rule(True))
        sides.addLayout(body, 2)

        # Actions
        self.drive_button = QPushButton("Drive")

        self.drive_button.setObjectName("primary")
        self.drive_button.clicked.connect(self.toggle_drive)

        local = QPushButton("Use pot and switches")

        local.clicked.connect(self.go_local)

        stray = QPushButton("Stray read of the key vault")

        stray.clicked.connect(lambda: self.send_action(proto.STRAY_READ))

        fail = QPushButton("Overwrite the stack canary")

        fail.clicked.connect(lambda: self.send_action(proto.STACK_CANARY))

        flip = QPushButton("Flip a bit in the self test state")

        flip.clicked.connect(lambda: self.send_action(proto.STATE_BIT))

        restart = QPushButton("Restart the engine")

        restart.clicked.connect(lambda: self.send_action(proto.RESTART))

        actions = QHBoxLayout()

        actions.addWidget(self.drive_button)
        actions.addWidget(local)
        actions.addStretch(1)
        actions.addWidget(named("Faults", "muted"))
        actions.addWidget(stray)
        actions.addWidget(fail)
        actions.addWidget(flip)
        actions.addWidget(restart)

        update = QPushButton("Update the car")

        update.setObjectName("primary")
        update.clicked.connect(self.update_car)

        service = QPushButton("Service mode")

        service.clicked.connect(self.enter_service)

        self.f_serial = named("No board in service mode", "muted")
        self.enroll_wanted = False
        self.enroll_running = False
        self.board_serial = ""
        self.enroll_job = QProcess(self)

        self.enroll_job.finished.connect(self.enroll_answer)
        self.enroll_job.errorOccurred.connect(self.enroll_answer)

        enroll = QPushButton("Enroll")

        enroll.setToolTip("Adds this board to the fleet: service mode,"
                          " a one time code from the server, enrolled")

        enroll.clicked.connect(self.fleet_enroll)

        check = QPushButton("Check")

        check.clicked.connect(lambda: self.bridge.type("check\n"))

        leave = QPushButton("Leave service mode")

        leave.clicked.connect(lambda: self.bridge.type("exit\n"))

        fleet = QHBoxLayout()

        fleet.addWidget(named("Fleet", "muted"))
        fleet.addWidget(update)
        fleet.addWidget(service)
        fleet.addWidget(self.f_serial)
        fleet.addStretch(1)
        fleet.addWidget(enroll)
        fleet.addWidget(check)
        fleet.addWidget(leave)

        pair = QPushButton("Pair with the cluster")

        pair.clicked.connect(lambda: self.send_action(proto.PAIR))

        forget = QPushButton("Forget the pairing")

        forget.clicked.connect(lambda: self.send_action(proto.FORGET))

        self.k_state = named("No key agreed in this session yet", "muted")
        keys = QHBoxLayout()

        keys.addWidget(named("Keys", "muted"))
        keys.addWidget(pair)
        keys.addWidget(forget)
        keys.addWidget(self.k_state)
        keys.addStretch(1)

        self.c_frames = named("...", "figure")
        self.c_refused = named("...", "figure")
        self.c_lost = named("...", "figure")
        counters = QHBoxLayout()

        counters.addWidget(named("Cluster console", "section"))
        counters.addStretch(1)

        for text, value in (("Frames received", self.c_frames),
                            ("Refused", self.c_refused),
                            ("Lost", self.c_lost)):
            counters.addSpacing(18)
            counters.addWidget(named(text, "muted"))
            counters.addWidget(value)

        self.log = QPlainTextEdit()

        self.log.setReadOnly(True)
        self.log.setFont(mono)
        self.log.setMaximumBlockCount(500)
        self.log.setFixedHeight(108)

        page = QVBoxLayout(self)

        page.setContentsMargins(22, 16, 22, 18)
        page.setSpacing(12)
        page.addLayout(top)
        page.addWidget(rule())
        page.addLayout(sides, 1)
        page.addWidget(rule())
        page.addLayout(actions)
        page.addLayout(keys)
        page.addLayout(fleet)
        page.addWidget(rule())
        page.addLayout(counters)
        page.addWidget(self.log)
        self.resize(1080, 820)

    def set_state(self, text, colour, hold_s=0.0):
        self.c_state.setText(text)
        self.state_led.set(colour is not None, colour)

        self.hold_until = time.monotonic() + hold_s

    def on_car_click(self, i):
        self.door_boxes[i].toggle()

    def on_event(self, line):
        if self.update_event(line):
            return

        m = TRIP.search(line)

        if m:
            trip = int(m.group(1))

            if self.trip is not None and trip != self.trip:
                self.restarts += 1

                self.c_restarts.setText("Restarts seen %d" % self.restarts)

                self.set_state("Engine restarted, now trip %d" % trip,
                               YELLOW, 4.0)

            self.trip = trip
            self.fail_code = ""

            self.c_trip.setText("Trip %d" % trip)

            return

        m = FAILED.search(line)

        if m:
            self.fail_code = m.group(1)

            self.set_state("Self test failed, code %s" % self.fail_code,
                           RED, 2.0)
        elif line.startswith("status lost"):
            self.set_state("Engine went silent", RED, 2.0)
        elif line.startswith("REFUSED"):
            self.set_state("Frame refused: bad authentication", RED, 2.0)
        elif line.startswith("key: paired"):
            self.k_state.setText("Paired, waiting for a key")
            self.set_state("Paired with the engine", GREEN, 3.0)
        elif line.startswith("key: agreed"):
            self.k_state.setText("Key number %s of this power up, in RAM only"
                                 % line.rsplit(" ", 1)[-1])
        elif line.startswith("key: pairing forgotten"):
            self.k_state.setText("Not paired")
            self.set_state("Pairing forgotten", YELLOW, 3.0)
        elif line.startswith("key: refused"):
            self.set_state("Refused, the car is not parked", RED, 3.0)
        elif line.startswith("key: REFUSED"):
            self.set_state("Key exchange refused: " + line[13:].strip(" ,"), RED, 4.0)
        elif line.startswith("status: engine parked"):
            self.set_state("Engine parked, going to service mode",
                           YELLOW, 3.0)
        elif line.startswith("service: refused"):
            self.enroll_wanted = False

            self.f_serial.setText("Refused: the car is not parked")

            self.set_state("Service refused, the car is not parked",
                           RED, 8.0)
        elif line.startswith("service: parked"):
            self.f_serial.setText("Engine is going to service mode")
            self.set_state("Engine is going to service mode", YELLOW, 10.0)
        elif line.startswith("serial "):
            self.f_serial.setText("In service mode, " + line)
            self.set_state("Engine in service mode", YELLOW, 3600.0)

            self.board_serial = line.split()[1].strip(",")

            if self.enroll_wanted:
                self.enroll_wanted = False

                self.enroll_board("not enrolled" not in line)
        elif line.startswith("enroll "):
            if line.startswith("enroll 0:"):
                self.f_serial.setText(
                    self.f_serial.text().replace("not enrolled", "enrolled"))

                self.set_state("Enrolled with the fleet server", GREEN, 6.0)
            else:
                self.set_state("Enrollment failed: "
                               + line.split(":", 1)[-1].strip(), RED, 6.0)
        elif line.startswith("check "):
            m = CHECKED.search(line)

            if m and m.group(1) == "0" and m.group(3) != "0":
                self.set_state("Release %s staged and verified"
                               % m.group(3), GREEN, 6.0)
            elif m and m.group(1) == "0":
                self.set_state("No newer release on the server", GREEN, 6.0)
            else:
                why = line.split("heartbeat", 1)[-1].split(",", 1)[-1]

                self.set_state("Check failed: " + why.strip(), RED, 6.0)
        elif line.startswith("fleet: "):
            self.set_state("Engine is back as the ECU, " + line[7:],
                           GREEN, 6.0)
        elif line.startswith("service: this build has no fleet"):
            self.update_step = ""

            self.update_timer.stop()

            self.set_state("This engine was built without a fleet,"
                           " run setup_local.py and build again", RED, 10.0)
        elif line.startswith("service: done"):
            self.f_serial.setText("No board in service mode")

            self.set_state("Left service mode, the engine is restarting",
                           YELLOW, 4.0)

    # Bao Fleet, with this PC as the network bridge

    # One button for the whole visit: service mode, check, stage, leave

    def update_car(self):
        if not self.port.isOpen():
            return

        self.update_timer.start(UPDATE_LIMIT_MS)

        if self.bridge.in_session():
            self.update_step = "check"

            self.bridge.type("check\n")
            self.set_state("Checking for an update", YELLOW, 90.0)
        else:
            self.update_step = "enter"

            self.enter_service()

    def enter_service(self):
        if not self.port.isOpen():
            return

        self.send_action(proto.SERVICE)
        self.f_serial.setText("Asking the engine for service mode")
        self.set_state("Asking the engine for service mode", YELLOW, 10.0)

    def update_gave_up(self):
        if self.update_step:
            self.update_step = ""

            self.set_state("Update did not finish, no answer from the engine",
                           RED, 8.0)

    def update_event(self, line):
        """Moves the update along. True when the line was its business."""

        if not self.update_step:
            return False

        if line.startswith("service: refused"):
            self.update_step = ""

            self.update_timer.stop()

            return False

        if self.update_step == "enter" and line.startswith("serial "):
            self.f_serial.setText("In service mode, " + line)

            if "not enrolled" in line:
                self.update_step = ""

                self.update_timer.stop()

                self.set_state("This board is not enrolled with the fleet",
                               RED, 8.0)
            else:
                self.update_step = "check"

                self.bridge.type("check\n")

                self.set_state("In service mode, checking for an update",
                               YELLOW, 90.0)

            return True

        if self.update_step == "check" and line.startswith("check "):
            m = CHECKED.search(line)

            if m and m.group(1) == "0" and m.group(2) != "0":
                self.update_result = ("Update %s downloaded, verified and"
                                      " staged" % m.group(3), GREEN)
            elif m and m.group(1) == "0":
                self.update_result = ("Already up to date", GREEN)
            else:
                why = line.split("heartbeat", 1)[-1].split(",", 1)[-1]
                self.update_result = ("Update refused: " + why.strip(), RED)

            self.update_step = ""

            self.update_timer.stop()

            self.set_state(self.update_result[0], self.update_result[1],
                           3600.0)

            return True

        return False

    def port_write(self, data):
        if self.port.isOpen():
            self.port.write(data)

    # One button to add a board to the fleet

    def fleet_enroll(self):
        if not self.port.isOpen():
            return

        self.enroll_wanted = True

        if self.bridge.in_session():
            self.bridge.type("serial\n")
        else:
            self.enter_service()

    def server_folder(self):
        """The folder of the running fleet server on this PC, or None."""

        here = os.path.dirname(os.path.abspath(__file__))
        settings = QSettings("Bao ECU", "panel")

        def live(folder):
            return bool(folder) and os.path.isfile(
                os.path.join(folder, ".env")) and os.path.isfile(
                os.path.join(folder, "docker-compose.yml"))

        for folder in (settings.value("server_folder", ""),
                       os.path.join(here, "..", "server")):
            if live(folder):
                return os.path.abspath(folder)

        folder = QFileDialog.getExistingDirectory(
            self, "Folder of the fleet server (it holds docker-compose.yml"
            " and .env)", here)

        if live(folder):
            settings.setValue("server_folder", folder)

            return folder

        return None

    def enroll_board(self, already):
        if already:
            self.set_state("This board is already enrolled", GREEN, 6.0)

            return

        if self.enroll_job.state() != QProcess.NotRunning:
            return

        folder = self.server_folder()

        if not folder:
            self.set_state("No fleet server folder chosen", RED, 8.0)

            return

        here = os.path.dirname(os.path.abspath(__file__))
        script = os.path.join(folder, "fleet_bench.py")

        if not os.path.isfile(script):
            script = os.path.join(here, "..", "server", "fleet_bench.py")

        env = QProcessEnvironment.systemEnvironment()

        env.insert("FLEET_SERVER_DIR", folder)
        self.enroll_job.setProcessEnvironment(env)
        self.enroll_job.setWorkingDirectory(folder)

        self.set_state("Asking the fleet server for board "
                       + self.board_serial, YELLOW, 60.0)

        self.enroll_running = True

        self.enroll_job.start(sys.executable,
                              [script, "enroll", self.board_serial])

    def enroll_answer(self, *_):
        if (self.enroll_job.state() != QProcess.NotRunning
                or not self.enroll_running):
            return

        self.enroll_running = False

        out = bytes(self.enroll_job.readAllStandardOutput()).decode(
            "ascii", "replace")

        out += bytes(self.enroll_job.readAllStandardError()).decode(
            "ascii", "replace")

        m = re.search(r"one time code: (\S+)", out)

        if m:
            self.set_state("Server knows the board, enrolling", YELLOW, 60.0)
            self.bridge.type("enroll %s\n" % m.group(1))

            return

        said = [l.strip() for l in out.splitlines() if l.strip()]

        self.set_state("Fleet server did not enroll the board: "
                       + (said[-1][:70] if said else "no answer"), RED, 12.0)

    # Serial port

    def fill_ports(self):
        current = self.ports.currentText()

        self.ports.clear()

        for info in QSerialPortInfo.availablePorts():
            self.ports.addItem(info.portName())

        if current:
            self.ports.setCurrentText(current)

    def toggle_port(self):
        if self.port.isOpen():
            self.port.close()
            self.open_button.setText("Connect")
            self.link.setText("Not connected")
            self.set_state("No data", None)

            return

        self.port.setPortName(self.ports.currentText())
        self.port.setBaudRate(115200)

        if not self.port.open(QIODevice.ReadWrite):
            self.link.setText("Cannot open: " + self.port.errorString())

            return

        self.open_button.setText("Disconnect")
        self.link.setText("Connected, showing the cluster")

        self.sent = {}

    def on_read(self):
        self.bridge.feed(bytes(self.port.readAll()))

    def on_text(self, data):
        self.rx_text += data.decode("ascii", "replace")

        while "\n" in self.rx_text:
            line, self.rx_text = self.rx_text.split("\n", 1)
            line = line.strip()

            if line and readable(line):
                self.on_line(line)

    def on_line(self, line):
        self.log.appendPlainText(line)

        m = STATUS.search(line)

        if not m:
            self.on_event(line)

            return

        self.speed_gauge.set_reported(int(m.group(1)))
        self.rpm_gauge.set_reported(int(m.group(2)))
        self.c_odo.setText("%06d km" % int(m.group(3)))
        self.c_door.set(m.group(4) == "1")
        self.c_brake.set(m.group(5) == "1")
        self.c_lamp.set(m.group(6) == "1")
        self.c_frames.setText(m.group(8))
        self.c_refused.setText(m.group(9))
        self.c_lost.setText(m.group(10))

        if time.monotonic() < self.hold_until:
            return

        state = m.group(7)

        if state == "in step":
            self.set_state("Running, in step with the cluster", GREEN)
        elif "SAFE" in state:
            text = "Safe state"

            if self.fail_code:
                text += ", self test code " + self.fail_code

            self.set_state(text, RED)
        elif "NOT PAIRED" in state:
            self.k_state.setText("Not paired")
            self.set_state("Not paired with an engine", YELLOW)
        elif "SERVICE" in state:
            self.set_state("Engine in service mode", YELLOW)
        else:
            self.set_state("No status from the engine", RED)

    # What the panel wants the engine to have

    def state(self):
        door_bits = 0

        for i, box in enumerate(self.door_boxes):
            if box.isChecked():
                door_bits |= 1 << i

        body_bits = 0

        for i, box in enumerate(self.body_boxes):
            if box.isChecked():
                body_bits |= 1 << i

        if self.rpm_auto.isChecked():
            rpm = proto.rpm_auto()
        else:
            rpm = proto.rpm(self.rpm_slider.value())

        return {"speed": proto.speed(self.slider.value()),
                "rpm": rpm,
                "doors": proto.doors(door_bits),
                "body": proto.body(body_bits)}

    def on_control(self, *_):
        auto = self.rpm_auto.isChecked()

        self.speed_label.setText("%d km/h" % self.slider.value())
        self.rpm_slider.setEnabled(not auto)

        if auto:
            self.rpm_slider.blockSignals(True)

            self.rpm_slider.setValue(
                proto.rpm_from_speed(self.slider.value()))

            self.rpm_slider.blockSignals(False)

        self.rpm_label.setText("%d rpm" % self.rpm_slider.value())
        self.speed_gauge.set_asked(self.slider.value())
        self.rpm_gauge.set_asked(self.rpm_slider.value())

        self.car.doors = [b.isChecked() for b in self.door_boxes]
        self.car.parking = self.body_boxes[1].isChecked()
        self.car.belt_off = self.body_boxes[2].isChecked()

        self.car.update()

        self.in_control = True

    def go_local(self):
        self.stop_drive()

        self.in_control = False
        self.sent = {}

        self.queue.extend(proto.action(proto.LOCAL))

    def send_odometer(self):
        text = self.odo_box.text().strip()

        if not text:
            return

        km = min(int(text), proto.ODOMETER_MAX)

        self.odo_box.setText(str(km))
        self.queue.extend(proto.odometer(km))

    def send_action(self, code):
        self.queue.extend(proto.action(code))

    def on_byte_tick(self):
        if not self.port.isOpen():
            self.queue.clear()

            return

        self.since_refresh += BYTE_GAP_MS

        if self.bridge.in_session():
            self.queue.clear()

            self.sent = {}

            return

        if not self.queue and self.in_control:
            want = self.state()

            if self.since_refresh >= REFRESH_MS:
                self.sent = {}
                self.since_refresh = 0

            for key in ("speed", "rpm", "doors", "body"):
                if self.sent.get(key) != want[key]:
                    self.queue.extend(want[key])

                    self.sent[key] = want[key]

                    break

        if self.queue:
            self.port.write(bytes([self.queue.popleft()]))

    # Scripted trip

    def toggle_drive(self):
        if self.drive_t is None:
            self.drive_t = 0.0

            self.drive_button.setText("Stop the drive")
            self.drive_timer.start(DRIVE_STEP_MS)
        else:
            self.stop_drive()

    def stop_drive(self):
        self.drive_timer.stop()

        self.drive_t = None

        self.drive_button.setText("Drive")

    def on_drive_tick(self):
        kmh, door_bits, body_bits = drive_at(self.drive_t)

        self.slider.setValue(kmh)

        for i, box in enumerate(self.door_boxes):
            box.setChecked(bool(door_bits & (1 << i)))

        check = self.body_boxes[3].isChecked()

        for i, box in enumerate(self.body_boxes[:3]):
            box.setChecked(bool(body_bits & (1 << i)))

        self.body_boxes[3].setChecked(check)

        self.drive_t += DRIVE_STEP_MS / 1000.0

        if self.drive_t > DRIVE[-1][0] + 1.0:
            self.stop_drive()


def main():
    app = QApplication(sys.argv)

    app.setStyle("Fusion")

    panel = Panel(sys.argv[1] if len(sys.argv) > 1 else None)

    panel.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
