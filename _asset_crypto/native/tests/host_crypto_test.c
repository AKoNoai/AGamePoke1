/*
 * Host-side C self-test for RFC 8439 ChaCha20, Poly1305, and PMAC v1 container.
 * Compile on any 64-bit compiler (clang / gcc / NDK host clang):
 *   clang -std=c11 -O2 -Wall -Wextra -Werror -DPMAC_ALLOW_DEV_KEY=1 \
 *         -I../include -I../src host_crypto_test.c \
 *         ../src/chacha20_poly1305.c ../src/pmac_container.c -o host_crypto_test
 *   ./host_crypto_test
 */
#include "chacha20_poly1305.h"
#include "pmac_container.h"
#include "pmac_format.h"

#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static void fail(const char *msg) {
    fprintf(stderr, "[FAIL] %s\n", msg);
    exit(1);
}

static void hex_to_bytes(const char *hex, uint8_t *out, size_t out_len) {
    for (size_t i = 0; i < out_len; ++i) {
        unsigned v = 0;
        if (sscanf(hex + i * 2, "%2x", &v) != 1) {
            fail("invalid hex vector");
        }
        out[i] = (uint8_t)v;
    }
}

static void test_rfc8439_chacha20_block(void) {
    uint8_t key[32];
    for (int i = 0; i < 32; ++i) key[i] = (uint8_t)i;
    const uint8_t nonce[12] = {
        0x00, 0x00, 0x00, 0x09, 0x00, 0x00, 0x00, 0x4a, 0x00, 0x00, 0x00, 0x00
    };
    uint8_t out[64];
    pmac_chacha20_block(key, 1u, nonce, out);

    uint8_t expected[64];
    hex_to_bytes(
        "10f1e7e4d13b5915500fdd1fa32071c4"
        "c7d1f4c733c068030422aa9ac3d46c4e"
        "d2826446079faa0914c2d705d98b02a2"
        "b5129cd1de164eb9cbd083e8a2503c4e",
        expected, 64
    );
    if (memcmp(out, expected, 64) != 0) {
        fail("RFC 8439 Section 2.3.2 ChaCha20 block mismatch");
    }
}

static void test_rfc8439_chacha20_encrypt_and_seek(void) {
    uint8_t key[32];
    for (int i = 0; i < 32; ++i) key[i] = (uint8_t)i;
    const uint8_t nonce[12] = {
        0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x4a, 0x00, 0x00, 0x00, 0x00
    };
    const char *pt =
        "Ladies and Gentlemen of the class of '99: If I could offer you only "
        "one tip for the future, sunscreen would be it.";
    size_t len = strlen(pt); /* 114 bytes */

    uint8_t expected[114];
    hex_to_bytes(
        "6e2e359a2568f98041ba0728dd0d6981"
        "e97e7aec1d4360c20a27afccfd9fae0b"
        "f91b65c5524733ab8f593dabcd62b357"
        "1639d624e65152ab8f530c359f0861d8"
        "07ca0dbf500d6a6156a38e088a22b65e"
        "52bc514d16ccf806818ce91ab7793736"
        "5af90bbf74a35be6b40b8eedf2785e42"
        "874d",
        expected, 114
    );

    uint8_t buf[114];
    memcpy(buf, pt, len);
    if (pmac_chacha20_xor_offset(key, nonce, 0, 1u, buf, len) != 0) {
        fail("chacha20_xor_offset failed");
    }
    if (memcmp(buf, expected, len) != 0) {
        fail("RFC 8439 Section 2.4.2 ciphertext mismatch");
    }

    /* Random unaligned slice decrypts across block boundary (offset 64) */
    const size_t slices[][2] = {
        {0, 1}, {13, 55}, {63, 2}, {64, 50}, {7, 107}, {113, 1}
    };
    for (size_t i = 0; i < sizeof(slices) / sizeof(slices[0]); ++i) {
        size_t off = slices[i][0];
        size_t slen = slices[i][1];
        uint8_t tmp[128];
        memcpy(tmp, expected + off, slen);
        if (pmac_chacha20_xor_offset(key, nonce, off, 1u, tmp, slen) != 0) {
            fail("slice decrypt failed");
        }
        if (memcmp(tmp, pt + off, slen) != 0) {
            fail("slice decrypt mismatch");
        }
    }
}

static void test_rfc8439_poly1305(void) {
    uint8_t otk[32];
    hex_to_bytes(
        "85d6be7857556d337f4452fe42d506a8"
        "0103808afb0db2fd4abff6af4149f51b",
        otk, 32
    );
    const char *msg = "Cryptographic Forum Research Group";
    uint8_t tag[16];
    pmac_poly1305_mac(otk, (const uint8_t *)msg, strlen(msg), tag);

    uint8_t expected[16];
    hex_to_bytes("a8061dc1305136c6c22b8baf0c0127a9", expected, 16);
    if (memcmp(tag, expected, 16) != 0) {
        fail("RFC 8439 Section 2.5.2 Poly1305 tag mismatch");
    }
}

int main(void) {
    test_rfc8439_chacha20_block();
    test_rfc8439_chacha20_encrypt_and_seek();
    test_rfc8439_poly1305();
    printf("[OK] All host C RFC 8439 ChaCha20 & Poly1305 tests passed! (active key_id=%u, dev=%d)\n",
           (unsigned)pmac_active_key_id(), pmac_is_dev_sample_key());
    return 0;
}
