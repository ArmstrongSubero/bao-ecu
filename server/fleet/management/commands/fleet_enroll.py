"""
fleet_enroll.py: open enrollment for a board from the command line

Copyright (c) 2026 Armstrong Subero
SPDX-License-Identifier: Apache-2.0

  python manage.py fleet_enroll SERIAL [NAME]

Adds the board if it is new and prints a one time enrollment code, the
same as the admin's "Open enrollment" action.
"""

import datetime

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from fleet import ca
from fleet.models import Device, Event


class Command(BaseCommand):
    help = "Open enrollment for a board and print its one time code"

    def add_arguments(self, parser):
        parser.add_argument("serial")
        parser.add_argument("name", nargs="?", default="")

    def handle(self, serial, name, **options):
        serial = serial.strip().lower()

        if len(serial) != 16 or any(c not in "0123456789abcdef" for c in serial):
            raise CommandError("A serial is 16 hex digits.")

        device, _ = Device.objects.get_or_create(serial=serial, defaults={"name": name})

        if device.status == Device.ACTIVE:
            raise CommandError("%s is already enrolled. Revoke it first." % serial)

        code, key = ca.new_enroll_code()
        device.enroll_key = key
        device.enroll_expires = timezone.now() + datetime.timedelta(hours=settings.FLEET_ENROLL_HOURS)
        device.status = Device.PENDING

        device.save()
        Event.objects.create(device=device, kind="enrollment opened", detail="command line")
        self.stdout.write(code)
