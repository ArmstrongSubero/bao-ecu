# Dockerfile: nginx in front of the Bao Fleet server
#
# Copyright (c) 2026 Armstrong Subero
# SPDX-License-Identifier: Apache-2.0

FROM nginx:1.27-alpine

RUN rm -f /etc/nginx/conf.d/default.conf
COPY fleet.conf.template /etc/nginx/templates/fleet.conf.template

EXPOSE 80 443 8443
