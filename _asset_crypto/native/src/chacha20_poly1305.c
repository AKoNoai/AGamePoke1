#include "chacha20_poly1305.h"

#include <string.h>

static inline uint32_t load32_le(const uint8_t *p) {
    return ((uint32_t)p[0])
         | ((uint32_t)p[1] << 8)
         | ((uint32_t)p[2] << 16)
         | ((uint32_t)p[3] << 24);
}

static inline void store32_le(uint8_t *p, uint32_t v) {
    p[0] = (uint8_t)(v & 0xFFu);
    p[1] = (uint8_t)((v >> 8) & 0xFFu);
    p[2] = (uint8_t)((v >> 16) & 0xFFu);
    p[3] = (uint8_t)((v >> 24) & 0xFFu);
}

static inline uint32_t rotl32(uint32_t v, unsigned c) {
    return (v << c) | (v >> (32u - c));
}

#define PMAC_QR(a, b, c, d) do {          \
    (a) += (b); (d) ^= (a); (d) = rotl32((d), 16u); \
    (c) += (d); (b) ^= (c); (b) = rotl32((b), 12u); \
    (a) += (b); (d) ^= (a); (d) = rotl32((d), 8u);  \
    (c) += (d); (b) ^= (c); (b) = rotl32((b), 7u);  \
} while (0)

void pmac_secure_zero(void *ptr, size_t len) {
    if (!ptr || len == 0) {
        return;
    }
    volatile uint8_t *p = (volatile uint8_t *)ptr;
    while (len--) {
        *p++ = 0u;
    }
#if defined(__GNUC__) || defined(__clang__)
    __asm__ __volatile__("" : : "r"(ptr) : "memory");
#endif
}

int pmac_ct_memeq(const uint8_t *a, const uint8_t *b, size_t len) {
    uint8_t diff = 0u;
    for (size_t i = 0; i < len; ++i) {
        diff |= (uint8_t)(a[i] ^ b[i]);
    }
    return diff == 0u;
}

void pmac_chacha20_block(
    const uint8_t key[32],
    uint32_t counter,
    const uint8_t nonce[12],
    uint8_t out[64]
) {
    const uint32_t c0 = 0x61707865u;
    const uint32_t c1 = 0x3320646Eu;
    const uint32_t c2 = 0x79622D32u;
    const uint32_t c3 = 0x6B206574u;

    const uint32_t k0 = load32_le(key + 0);
    const uint32_t k1 = load32_le(key + 4);
    const uint32_t k2 = load32_le(key + 8);
    const uint32_t k3 = load32_le(key + 12);
    const uint32_t k4 = load32_le(key + 16);
    const uint32_t k5 = load32_le(key + 20);
    const uint32_t k6 = load32_le(key + 24);
    const uint32_t k7 = load32_le(key + 28);

    const uint32_t n0 = load32_le(nonce + 0);
    const uint32_t n1 = load32_le(nonce + 4);
    const uint32_t n2 = load32_le(nonce + 8);

    uint32_t x0 = c0, x1 = c1, x2 = c2, x3 = c3;
    uint32_t x4 = k0, x5 = k1, x6 = k2, x7 = k3;
    uint32_t x8 = k4, x9 = k5, x10 = k6, x11 = k7;
    uint32_t x12 = counter, x13 = n0, x14 = n1, x15 = n2;

    for (int i = 0; i < 10; ++i) {
        /* Column rounds */
        PMAC_QR(x0, x4, x8,  x12);
        PMAC_QR(x1, x5, x9,  x13);
        PMAC_QR(x2, x6, x10, x14);
        PMAC_QR(x3, x7, x11, x15);
        /* Diagonal rounds */
        PMAC_QR(x0, x5, x10, x15);
        PMAC_QR(x1, x6, x11, x12);
        PMAC_QR(x2, x7, x8,  x13);
        PMAC_QR(x3, x4, x9,  x14);
    }

    store32_le(out + 0,  x0  + c0);
    store32_le(out + 4,  x1  + c1);
    store32_le(out + 8,  x2  + c2);
    store32_le(out + 12, x3  + c3);
    store32_le(out + 16, x4  + k0);
    store32_le(out + 20, x5  + k1);
    store32_le(out + 24, x6  + k2);
    store32_le(out + 28, x7  + k3);
    store32_le(out + 32, x8  + k4);
    store32_le(out + 36, x9  + k5);
    store32_le(out + 40, x10 + k6);
    store32_le(out + 44, x11 + k7);
    store32_le(out + 48, x12 + counter);
    store32_le(out + 52, x13 + n0);
    store32_le(out + 56, x14 + n1);
    store32_le(out + 60, x15 + n2);
}

int pmac_chacha20_xor_offset(
    const uint8_t key[32],
    const uint8_t nonce[12],
    uint64_t byte_offset,
    uint32_t initial_counter,
    uint8_t *buf,
    size_t len
) {
    if (len == 0) {
        return 0;
    }
    if (!buf) {
        return -1;
    }

    uint64_t block_idx = byte_offset >> 6;
    size_t block_off = (size_t)(byte_offset & 63u);
    uint64_t start_ctr = (uint64_t)initial_counter + block_idx;
    uint64_t num_blocks = ((uint64_t)block_off + (uint64_t)len + 63u) >> 6;
    if (start_ctr > UINT64_C(0xFFFFFFFF) ||
        num_blocks == 0 ||
        (start_ctr + num_blocks - 1u) > UINT64_C(0xFFFFFFFF)) {
        return -1;
    }

    uint32_t counter = (uint32_t)start_ctr;
    uint8_t ks[64];
    size_t pos = 0;

    while (pos < len) {
        pmac_chacha20_block(key, counter, nonce, ks);
        size_t avail = 64u - block_off;
        size_t take = (len - pos < avail) ? (len - pos) : avail;

        size_t i = 0;
        if (block_off == 0 && take == 64u) {
            /* Fast 8-byte word XOR for full aligned keystream blocks */
            for (; i < 64u; i += 8u) {
                uint64_t a, b;
                memcpy(&a, buf + pos + i, 8u);
                memcpy(&b, ks + i, 8u);
                a ^= b;
                memcpy(buf + pos + i, &a, 8u);
            }
        } else {
            for (; i < take; ++i) {
                buf[pos + i] ^= ks[block_off + i];
            }
        }

        pos += take;
        block_off = 0;
        if (pos < len) {
            counter += 1u;
        }
    }

    pmac_secure_zero(ks, sizeof(ks));
    return 0;
}

/*
 * RFC 8439 Poly1305 using 5x26-bit limbs (mod 2^130 - 5), portable across
 * 32/64-bit compilers without __uint128_t, constant-time final reduction.
 */
void pmac_poly1305_mac(
    const uint8_t otk[32],
    const uint8_t *msg,
    size_t len,
    uint8_t tag[16]
) {
    /* Clamp r per RFC 8439 Section 2.5 */
    uint32_t r0 = (load32_le(otk + 0)       ) & 0x3FFFFFFu;
    uint32_t r1 = (load32_le(otk + 3)  >> 2 ) & 0x3FFFF03u;
    uint32_t r2 = (load32_le(otk + 6)  >> 4 ) & 0x3FFC0FFu;
    uint32_t r3 = (load32_le(otk + 9)  >> 6 ) & 0x3F03FFFu;
    uint32_t r4 = (load32_le(otk + 12) >> 8 ) & 0x00FFFFFu;

    uint32_t s1 = r1 * 5u;
    uint32_t s2 = r2 * 5u;
    uint32_t s3 = r3 * 5u;
    uint32_t s4 = r4 * 5u;

    uint32_t h0 = 0u, h1 = 0u, h2 = 0u, h3 = 0u, h4 = 0u;

    size_t pos = 0;
    while (pos < len) {
        uint8_t tmp[16];
        const uint8_t *blk;
        uint32_t hibit;

        if (len - pos >= 16u) {
            blk = msg + pos;
            hibit = (1u << 24);
            pos += 16u;
        } else {
            size_t rem = len - pos;
            memset(tmp, 0, sizeof(tmp));
            memcpy(tmp, msg + pos, rem);
            tmp[rem] = 0x01u;
            blk = tmp;
            hibit = 0u;
            pos = len;
        }

        /* h += m */
        h0 += (load32_le(blk + 0)       ) & 0x3FFFFFFu;
        h1 += (load32_le(blk + 3)  >> 2 ) & 0x3FFFFFFu;
        h2 += (load32_le(blk + 6)  >> 4 ) & 0x3FFFFFFu;
        h3 += (load32_le(blk + 9)  >> 6 ) & 0x3FFFFFFu;
        h4 += (load32_le(blk + 12) >> 8 ) | hibit;

        /* h *= r (mod 2^130 - 5) */
        uint64_t d0 = ((uint64_t)h0 * r0) + ((uint64_t)h1 * s4) + ((uint64_t)h2 * s3)
                    + ((uint64_t)h3 * s2) + ((uint64_t)h4 * s1);
        uint64_t d1 = ((uint64_t)h0 * r1) + ((uint64_t)h1 * r0) + ((uint64_t)h2 * s4)
                    + ((uint64_t)h3 * s3) + ((uint64_t)h4 * s2);
        uint64_t d2 = ((uint64_t)h0 * r2) + ((uint64_t)h1 * r1) + ((uint64_t)h2 * r0)
                    + ((uint64_t)h3 * s4) + ((uint64_t)h4 * s3);
        uint64_t d3 = ((uint64_t)h0 * r3) + ((uint64_t)h1 * r2) + ((uint64_t)h2 * r1)
                    + ((uint64_t)h3 * r0) + ((uint64_t)h4 * s4);
        uint64_t d4 = ((uint64_t)h0 * r4) + ((uint64_t)h1 * r3) + ((uint64_t)h2 * r2)
                    + ((uint64_t)h3 * r1) + ((uint64_t)h4 * r0);

        /* Partial reduction mod 2^130 - 5 */
        uint32_t c;
        c = (uint32_t)(d0 >> 26); h0 = (uint32_t)d0 & 0x3FFFFFFu;
        d1 += c; c = (uint32_t)(d1 >> 26); h1 = (uint32_t)d1 & 0x3FFFFFFu;
        d2 += c; c = (uint32_t)(d2 >> 26); h2 = (uint32_t)d2 & 0x3FFFFFFu;
        d3 += c; c = (uint32_t)(d3 >> 26); h3 = (uint32_t)d3 & 0x3FFFFFFu;
        d4 += c; c = (uint32_t)(d4 >> 26); h4 = (uint32_t)d4 & 0x3FFFFFFu;
        h0 += c * 5u; c = h0 >> 26; h0 &= 0x3FFFFFFu;
        h1 += c;
    }

    /* Full carry chain */
    uint32_t c;
    c = h1 >> 26; h1 &= 0x3FFFFFFu;
    h2 += c; c = h2 >> 26; h2 &= 0x3FFFFFFu;
    h3 += c; c = h3 >> 26; h3 &= 0x3FFFFFFu;
    h4 += c; c = h4 >> 26; h4 &= 0x3FFFFFFu;
    h0 += c * 5u; c = h0 >> 26; h0 &= 0x3FFFFFFu;
    h1 += c;

    /* Compute g = h + 5 - 2^130 (= h - p) */
    uint32_t g0 = h0 + 5u; c = g0 >> 26; g0 &= 0x3FFFFFFu;
    uint32_t g1 = h1 + c;  c = g1 >> 26; g1 &= 0x3FFFFFFu;
    uint32_t g2 = h2 + c;  c = g2 >> 26; g2 &= 0x3FFFFFFu;
    uint32_t g3 = h3 + c;  c = g3 >> 26; g3 &= 0x3FFFFFFu;
    uint32_t g4 = h4 + c - (1u << 26);

    /* Constant-time select h if h < p (g4 sign bit set), else g */
    uint32_t mask = (g4 >> 31) - 1u; /* 0xFFFFFFFF if h >= p, 0 if h < p */
    g0 &= mask; g1 &= mask; g2 &= mask; g3 &= mask; g4 &= mask;
    mask = ~mask;
    h0 = (h0 & mask) | g0;
    h1 = (h1 & mask) | g1;
    h2 = (h2 & mask) | g2;
    h3 = (h3 & mask) | g3;
    h4 = (h4 & mask) | g4;

    /* Pack 5x26-bit limbs into 4x32-bit words (mod 2^128) */
    uint32_t w0 = (h0      ) | (h1 << 26);
    uint32_t w1 = (h1 >> 6 ) | (h2 << 20);
    uint32_t w2 = (h2 >> 12) | (h3 << 14);
    uint32_t w3 = (h3 >> 18) | (h4 << 8);

    /* Add s = otk[16..31] mod 2^128 */
    uint64_t f;
    f = (uint64_t)w0 + load32_le(otk + 16);             w0 = (uint32_t)f;
    f = (uint64_t)w1 + load32_le(otk + 20) + (f >> 32); w1 = (uint32_t)f;
    f = (uint64_t)w2 + load32_le(otk + 24) + (f >> 32); w2 = (uint32_t)f;
    f = (uint64_t)w3 + load32_le(otk + 28) + (f >> 32); w3 = (uint32_t)f;

    store32_le(tag + 0,  w0);
    store32_le(tag + 4,  w1);
    store32_le(tag + 8,  w2);
    store32_le(tag + 12, w3);
}
