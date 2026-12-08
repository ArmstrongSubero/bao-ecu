"""
views.py: the device API of a Bao Fleet server

Copyright (c) 2026 Armstrong Subero
SPDX-License-Identifier: Apache-2.0

nginx terminates TLS on the device port, checks the client certificate
against the fleet CA and passes it on in headers with the proxy secret.
Every answer is short plain text or raw bytes so the board needs no JSON.

  POST /device/v1/enroll     no client certificate yet, see ca.py
  GET  /device/v1/manifest   newest published release
  GET  /device/v1/image/N    the signed release image N
  POST /device/v1/heartbeat  "version N" and "status TEXT" lines
"""

import hmac
from urllib.parse import unquote

from cryptography import x509
from cryptography.hazmat.primitives import serialization
from django.conf import settings
from django.db import transaction
from django.http import FileResponse, HttpResponse
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET, require_POST

from . import ca
from .models import Device, Event, Release


def text(body, status=200):
    r = HttpResponse(body, status=status, content_type="text/plain")
    r["Content-Length"] = str(len(r.content))

    return r


def _address(request):
    return request.META.get("HTTP_X_REAL_IP") or request.META.get("REMOTE_ADDR", "")


def _from_proxy(request):
    got = request.META.get("HTTP_X_FLEET_PROXY", "")

    return bool(got) and hmac.compare_digest(got, settings.FLEET_PROXY_SECRET)


def _log(kind, detail="", device=None, request=None):
    Event.objects.create(kind=kind, detail=detail[:300], device=device,
                         address=_address(request) if request else "")


def device_from_request(request):
    """The active device whose certificate nginx verified, or None."""

    if not _from_proxy(request):
        return None

    if request.META.get("HTTP_X_CLIENT_VERIFY") != "SUCCESS":
        return None

    pem = unquote(request.META.get("HTTP_X_CLIENT_CERT", ""))

    if not pem:
        return None

    try:
        cert = x509.load_pem_x509_certificate(pem.encode())
    except ValueError:
        return None

    return Device.objects.filter(cert_fingerprint=ca.fingerprint(cert)).first()


def _authorised(request):
    device = device_from_request(request)

    if device is None:
        _log("refused", "no valid device certificate", request=request)

        return None, text("unknown device\n", 403)

    if device.status != Device.ACTIVE:
        _log("refused", "device is %s" % device.status, device, request)

        return None, text("device %s\n" % device.status, 403)

    return device, None


@csrf_exempt
@require_POST
def enroll(request):
    if not _from_proxy(request):
        return text("refused\n", 403)

    fields = ca.parse_fields(request.body[:2048])
    serial = fields.get("serial", "").lower()

    with transaction.atomic():
        device = Device.objects.select_for_update().filter(serial=serial).first()

        if device is None or device.status != Device.PENDING or not device.enroll_key:
            _log("enroll refused", "no enrollment open for %s" % serial[:16], device, request)

            return text("no enrollment open\n", 403)

        if device.enroll_expires is None or device.enroll_expires < timezone.now():
            _log("enroll refused", "code expired", device, request)

            return text("code expired\n", 403)

        try:
            pub = ca.check_enrollment(fields, device.enroll_key)
        except ca.EnrollError as e:
            _log("enroll refused", str(e), device, request)

            return text("%s\n" % e, 403)

        cert = ca.issue_device_cert(serial, pub)
        device.public_key = fields["pub"].lower()
        device.cert_pem = cert.public_bytes(serialization.Encoding.PEM).decode()
        device.cert_fingerprint = ca.fingerprint(cert)
        device.cert_expires = cert.not_valid_after_utc
        device.enrolled_at = timezone.now()
        device.enroll_key = ""
        device.enroll_expires = None
        device.status = Device.ACTIVE

        device.save()

    _log("enrolled", "certificate issued", device, request)

    der = cert.public_bytes(serialization.Encoding.DER)
    r = HttpResponse(der, content_type="application/octet-stream")
    r["Content-Length"] = str(len(der))

    return r


@require_GET
def manifest(request):
    device, refusal = _authorised(request)

    if refusal:
        return refusal

    release = Release.objects.filter(published=True).order_by("-version").first()

    if release is None:
        return text("release 0\n")

    return text("release %d\nsize %d\nsha256 %s\n" % (release.version, release.size, release.sha256))


@require_GET
def image(request, version):
    device, refusal = _authorised(request)

    if refusal:
        return refusal

    release = Release.objects.filter(published=True, version=version).first()

    if release is None:
        return text("no such release\n", 404)

    _log("download", "release %d" % version, device, request)

    r = FileResponse(release.image.open("rb"), content_type="application/octet-stream")
    r["Content-Length"] = str(release.size)

    return r


@csrf_exempt
@require_POST
def heartbeat(request):
    device, refusal = _authorised(request)

    if refusal:
        return refusal

    fields = ca.parse_fields(request.body[:1024])
    old = device.firmware_version

    try:
        device.firmware_version = int(fields.get("version", ""))
    except ValueError:
        pass

    device.last_status = fields.get("status", "")[:100]
    device.last_seen = timezone.now()
    device.last_address = _address(request)

    device.save(update_fields=["firmware_version", "last_status", "last_seen", "last_address"])

    if old != device.firmware_version:
        _log("version", "now running release %s" % device.firmware_version, device, request)

    return text("ok\n")
