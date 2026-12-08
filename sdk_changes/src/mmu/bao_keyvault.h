/*
 * bao_keyvault.h: device identity key kept away from supervisor code
 *
 * Copyright (c) 2026 Armstrong Subero
 * SPDX-License-Identifier: Apache-2.0
 *
 * Only in BAO_MMU builds.
 */

#ifndef BAO_KEYVAULT_H
#define BAO_KEYVAULT_H

#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

#define KEYVAULT_BASE        0x603D9000u
#define KEYVAULT_END         0x603DA000u

#define KEYVAULT_OK           0
#define KEYVAULT_EMPTY        1     /* keyvault_status: no key yet          */
#define KEYVAULT_ERR_EXISTS  (-1)   /* keyvault_generate: a key is there    */
#define KEYVAULT_ERR_NOKEY   (-2)   /* no key, or the record is damaged      */
#define KEYVAULT_ERR_HW      (-3)   /* TRNG, PKE or RRAM call failed         */
#define KEYVAULT_ERR_ARG     (-4)

#define KEYVAULT_DESTROY_MAGIC  0x44455354u   /* "DEST" */

/* KEYVAULT_OK when a good key is stored, KEYVAULT_EMPTY when the vault has
   never held one, KEYVAULT_ERR_NOKEY when the record is damaged. */
int keyvault_status(void);

/* Makes a P256 key from the TRNG and stores it, once. */
int keyvault_generate(void);

/* The public key, x then y, 32 bytes each, big endian. */
int keyvault_public_key(uint8_t pub[64]);

/* ECDSA P256 signature (r then s) of a 32 byte SHA256 hash, RFC 6979 nonce. */
int keyvault_sign_hash(const uint8_t hash[32], uint8_t sig[64]);

/* Erases the key, for decommissioning a board. */
int keyvault_destroy(uint32_t magic);

#ifdef __cplusplus
}
#endif

#endif
