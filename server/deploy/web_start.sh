#!/bin/sh
# web_start.sh: applies migrations, then runs the Django server
#
# Copyright (c) 2026 Armstrong Subero
# SPDX-License-Identifier: Apache-2.0

set -e
python manage.py migrate --noinput
exec gunicorn fleet_server.wsgi:application --bind 0.0.0.0:8000 --workers 3 --access-logfile -
