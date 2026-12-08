/*
 * fleet_link.h: TCP through a network bridge on UART2
 *
 * Copyright (c) 2026 Armstrong Subero
 * SPDX-License-Identifier: Apache-2.0
 *
 * The Dabao has no network of its own.
 */

#ifndef FLEET_LINK_H
#define FLEET_LINK_H

#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

#define FLEET_LINK_BAUD        1000000u
#define FLEET_LINK_MAX_DATA    1024u

#define FLEET_LINK_OK           0
#define FLEET_LINK_ERR_TIMEOUT (-1)
#define FLEET_LINK_ERR_FRAME   (-2)
#define FLEET_LINK_ERR_BRIDGE  (-3)

void fleet_link_init(void);
int fleet_link_open(const char *host, uint16_t port);
int fleet_link_send(const uint8_t *data, uint32_t len);

/* Bytes received (1 to max), 0 when nothing came in timeout_ms,
   FLEET_LINK_RECV_CLOSED when the peer closed, or an error. */
#define FLEET_LINK_RECV_CLOSED (-100)
int fleet_link_recv(uint8_t *buf, uint32_t max, uint32_t timeout_ms);

int fleet_link_close(void);

/* Up to max bytes typed on the bridge's console, 0 when none. */
int fleet_link_input(char *buf, uint32_t max);

#ifdef __cplusplus
}
#endif

#endif
