"""
urls.py: Bao Fleet server routes

Copyright (c) 2026 Armstrong Subero
SPDX-License-Identifier: Apache-2.0
"""

from django.contrib import admin
from django.urls import include, path
from django.views.generic import RedirectView

admin.site.site_header = "Bao Fleet"
admin.site.site_title = "Bao Fleet"
admin.site.index_title = "Fleet"

urlpatterns = [
    path("", RedirectView.as_view(url="/admin/")),
    path("admin/", admin.site.urls),
    path("device/v1/", include("fleet.urls")),
]
