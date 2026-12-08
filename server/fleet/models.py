"""
models.py: devices, releases and the audit log of a Bao Fleet server

Copyright (c) 2026 Armstrong Subero
SPDX-License-Identifier: Apache-2.0
"""

from django.db import models


class Device(models.Model):
    PENDING = "pending"
    ACTIVE = "active"
    REVOKED = "revoked"
    STATUS = [(PENDING, "Waiting to enroll"), (ACTIVE, "Active"), (REVOKED, "Revoked")]

    serial = models.CharField(max_length=16, unique=True,
                              help_text="The 16 hex digit serial the board prints at first boot.")

    name = models.CharField(max_length=100, blank=True)
    status = models.CharField(max_length=10, choices=STATUS, default=PENDING)
    enroll_key = models.CharField(max_length=64, blank=True, editable=False)
    enroll_expires = models.DateTimeField(null=True, blank=True, editable=False)
    public_key = models.CharField(max_length=128, blank=True, editable=False)
    cert_pem = models.TextField(blank=True, editable=False)
    cert_fingerprint = models.CharField(max_length=64, blank=True, editable=False, db_index=True)
    cert_expires = models.DateTimeField(null=True, blank=True, editable=False)
    enrolled_at = models.DateTimeField(null=True, blank=True, editable=False)
    firmware_version = models.PositiveIntegerField(null=True, blank=True, editable=False)
    last_status = models.CharField(max_length=100, blank=True, editable=False)
    last_seen = models.DateTimeField(null=True, blank=True, editable=False)
    last_address = models.CharField(max_length=64, blank=True, editable=False)
    notes = models.TextField(blank=True)
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["serial"]

    def __str__(self):
        return self.name or self.serial


class Release(models.Model):
    version = models.PositiveIntegerField(unique=True)

    image = models.FileField(upload_to="releases/",
                             help_text="The .baou file made by sign_release.py on your own machine.")

    sha256 = models.CharField(max_length=64, editable=False)
    size = models.PositiveIntegerField(editable=False, default=0)

    published = models.BooleanField(default=False,
                                    help_text="Devices only see the newest published release.")

    sbom = models.FileField(upload_to="sbom/", blank=True,
                            help_text="CycloneDX SBOM for this release, for vulnerability tracking.")

    notes = models.TextField(blank=True)
    uploaded = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-version"]

    def __str__(self):
        return "Release %d" % self.version


class Event(models.Model):
    time = models.DateTimeField(auto_now_add=True, db_index=True)
    device = models.ForeignKey(Device, null=True, blank=True, on_delete=models.SET_NULL)
    kind = models.CharField(max_length=30)
    detail = models.CharField(max_length=300, blank=True)
    address = models.CharField(max_length=64, blank=True)

    class Meta:
        ordering = ["-time"]

    def __str__(self):
        return "%s %s" % (self.kind, self.detail)
