#ifndef PMAC_CHACHA20_POLY1305_H
#define PMAC_CHACHA20_POLY1305_H

#include <stddef.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

void pmac_secure_zero(void *ptr, size_t len);
int  pmac_ct_memeq(const uint8_t *a, const uint8_t *b, size_t len);

/* RFC 8439 Section 2.3 ChaCha20 block function (64-byte output). */
void pmac_chacha20_block(
    const uint8_t key[32],
    uint32_t counter,
    const uint8_t nonce[12],
    uint8_t out[64]
);

/*
 * XOR `buf[0..len)` in-place with RFC 8439 ChaCha20 keystream starting at
 * `byte_offset` relative to block counter `initial_counter` (1 for PMAC v1).
 * Returns 0 on success, -1 on 32-bit block counter overflow.
 */
int pmac_chacha20_xor_offset(
    const uint8_t key[32],
    const uint8_t nonce[12],
    uint64_t byte_offset,
    uint32_t initial_counter,
    uint8_t *buf,
    size_t len
);

/* RFC 8439 Section 2.5 Poly1305 one-shot MAC (16-byte tag output). */
void pmac_poly1305_mac(
    const uint8_t otk[32],
    const uint8_t *msg,
    size_t len,
    uint8_t tag[16]
);

#ifdef __cplusplus
}
#endif

#endif /* PMAC_CHACHA20_POLY1305_H */
