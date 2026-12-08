# Dockerfile: the Bao Fleet Django server
#
# Copyright (c) 2026 Armstrong Subero
# SPDX-License-Identifier: Apache-2.0

FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /fleet

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY manage.py .
COPY fleet_server fleet_server
COPY fleet fleet
COPY tools tools
COPY deploy/web_start.sh /usr/local/bin/web_start.sh

RUN chmod +x /usr/local/bin/web_start.sh && python manage.py collectstatic --noinput -v0

EXPOSE 8000
CMD ["web_start.sh"]
