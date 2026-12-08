/*
 * main.c: device key vault demo
 *
 * Copyright (c) 2026 Armstrong Subero
 * SPDX-License-Identifier: Apache-2.0
 *
 * Built with the MMU sandbox (the bao_mmu file in this folder).
 */

#include "bao.h"
#include "hardware/sha.h"
#include "hardware/sign.h"
#include "bao_keyvault.h"

static void print_hex(const char *label, const uint8_t *p, uint32_t n)
{
    mini_printf("%s", label);

    for (uint32_t i = 0; i < n; i++)
        mini_printf("%02x", p[i]);

    mini_printf("\r\n");
}

int main(void)
{
    uint8_t pub[64];
    uint8_t hash[32];
    uint8_t sig[64];
    uint8_t serial[32];
    sha256_ctx_t ctx;

    bao_init();
    mini_printf("\r\nkeyvault demo\r\n");

    int st = keyvault_status();
    mini_printf("status %d\r\n", st);

    if (st == KEYVAULT_EMPTY) {
        int rc = keyvault_generate();
        mini_printf("generate %d\r\n", rc);
    }

    mini_printf("generate again %d\r\n", keyvault_generate());

    if (keyvault_public_key(pub) != KEYVAULT_OK) {
        mini_printf("no key\r\n");

        for (;;) { }
    }

    print_hex("pub ", pub, 64);

    sha256_stream_init(&ctx);
    sha256_stream_update(&ctx, pub, 64);
    sha256_stream_final(&ctx, serial);
    print_hex("serial ", serial, 8);

    const char msg[] = "keyvault test message";
    sha256_stream_init(&ctx);
    sha256_stream_update(&ctx, (const uint8_t *)msg, sizeof(msg) - 1);
    sha256_stream_final(&ctx, hash);

    mini_printf("sign %d\r\n", keyvault_sign_hash(hash, sig));
    print_hex("sig ", sig, 64);
    mini_printf("verify %d\r\n", ecdsa_verify_hash(PKE_SECP256R1, pub, hash, 32, sig));
    hash[0] ^= 1;
    mini_printf("verify altered %d\r\n", ecdsa_verify_hash(PKE_SECP256R1, pub, hash, 32, sig));

    mini_printf("reading the vault from main\r\n");
    volatile const uint8_t *vault = (volatile const uint8_t *)KEYVAULT_BASE;
    mini_printf("read %02x\r\n", vault[8]);
    mini_printf("not reached\r\n");

    for (;;) { }
}
