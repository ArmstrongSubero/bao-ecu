"""
admin.py: the fleet pages of the Bao Fleet admin

Copyright (c) 2026 Armstrong Subero
SPDX-License-Identifier: Apache-2.0
"""

import datetime
import hashlib

from django import forms
from django.conf import settings
from django.contrib import admin, messages
from django.utils import timezone

from . import ca
from .models import Device, Event, Release


@admin.register(Device)
class DeviceAdmin(admin.ModelAdmin):
    list_display = ("serial", "name", "status", "firmware_version", "last_status",
                    "last_seen", "cert_expires")

    list_filter = ("status", "firmware_version")
    search_fields = ("serial", "name", "notes")

    readonly_fields = ("status", "enroll_expires", "public_key", "cert_fingerprint",
                       "cert_expires", "enrolled_at", "firmware_version", "last_status",
                       "last_seen", "last_address", "cert_pem")

    actions = ["open_enrollment", "revoke"]

    @admin.action(description="Open enrollment and show a one time code")
    def open_enrollment(self, request, queryset):
        for device in queryset:
            if device.status == Device.ACTIVE:
                self.message_user(request, "%s is already enrolled. Revoke it first to enroll "
                                  "it again." % device.serial, messages.ERROR)

                continue

            code, key = ca.new_enroll_code()
            device.enroll_key = key

            device.enroll_expires = timezone.now() + datetime.timedelta(
                hours=settings.FLEET_ENROLL_HOURS)

            device.status = Device.PENDING
            device.public_key = ""
            device.cert_pem = ""
            device.cert_fingerprint = ""
            device.cert_expires = None

            device.save()

            Event.objects.create(device=device, kind="enrollment opened",
                                 detail="by %s" % request.user)

            self.message_user(request, "%s: type  enroll %s  on the board's console. The code "
                              "works once and lasts %d hours. It is not shown again."
                              % (device.serial, code, settings.FLEET_ENROLL_HOURS),
                              messages.WARNING)

    @admin.action(description="Revoke (the server refuses it from now on)")
    def revoke(self, request, queryset):
        for device in queryset:
            device.status = Device.REVOKED
            device.enroll_key = ""
            device.enroll_expires = None

            device.save()
            Event.objects.create(device=device, kind="revoked", detail="by %s" % request.user)

        self.message_user(request, "Revoked %d device(s)." % queryset.count())


class ReleaseForm(forms.ModelForm):
    class Meta:
        model = Release
        fields = ("image", "published", "sbom", "notes")

    def clean_image(self):
        f = self.cleaned_data["image"]
        data = f.read()

        f.seek(0)

        try:
            version = ca.check_release(data)
        except ValueError as e:
            raise forms.ValidationError(str(e))

        others = Release.objects.filter(version=version)

        if self.instance.pk:
            others = others.exclude(pk=self.instance.pk)

        if others.exists():
            raise forms.ValidationError("Release %d is already uploaded." % version)

        self.instance.version = version
        self.instance.sha256 = hashlib.sha256(data).hexdigest()
        self.instance.size = len(data)

        return f


@admin.register(Release)
class ReleaseAdmin(admin.ModelAdmin):
    form = ReleaseForm
    list_display = ("version", "published", "size", "sha256", "uploaded", "devices_running")
    list_editable = ("published",)
    readonly_fields = ("version", "sha256", "size", "uploaded")

    @admin.display(description="Devices running it")
    def devices_running(self, obj):
        return Device.objects.filter(firmware_version=obj.version).count()


@admin.register(Event)
class EventAdmin(admin.ModelAdmin):
    list_display = ("time", "kind", "device", "detail", "address")
    list_filter = ("kind",)
    search_fields = ("detail", "device__serial")

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
