"""
urls.py: device API routes

Copyright (c) 2026 Armstrong Subero
SPDX-License-Identifier: Apache-2.0
"""

from django.urls import path

from . import views

urlpatterns = [
    path("enroll", views.enroll),
    path("manifest", views.manifest),
    path("image/<int:version>", views.image),
    path("heartbeat", views.heartbeat),
]
