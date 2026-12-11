#include "pmac_container.h"
#include "chacha20_poly1305.h"
#include "pmac_key_gen.h"

#include <string.h>

static inline uint16_t read_u16_le(const uint8_t *p) {
    return (uint16_t)((uint16_t)p[0] | ((uint16_t)p[1] << 8));
}

static inline uint64_t read_u64_le(const uint8_t *p) {
    return ((uint64_t)p[0])
         | ((uint64_t)p[1] << 8)
         | ((uint64_t)p[2] << 16)
         | ((uint64_t)p[3] << 24)
         | ((uint64_t)p[4] << 32)
         | ((uint64_t)p[5] << 40)
         | ((uint64_t)p[6] << 48)
         | ((uint64_t)p[7] << 56);
}

pmac_status_t pmac_parse_and_verify(
    const uint8_t raw_hdr[PMAC_HEADER_SIZE],
    uint64_t total_size,
    int check_total_size,
    pmac_header_t *out_hdr
) {
    if (!raw_hdr || !out_hdr) {
        return PMAC_STATUS_BAD_FORMAT;
    }

    if (raw_hdr[0] != (uint8_t)PMAC_MAGIC_0 ||
        raw_hdr[1] != (uint8_t)PMAC_MAGIC_1 ||
        raw_hdr[2] != (uint8_t)PMAC_MAGIC_2 ||
        raw_hdr[3] != (uint8_t)PMAC_MAGIC_3) {
        return PMAC_STATUS_NOT_PMAC;
    }

    uint8_t version = raw_hdr[4];
    uint8_t flags = raw_hdr[5];
    uint16_t key_id = read_u16_le(raw_hdr + 6);
    uint64_t plain_size = read_u64_le(raw_hdr + 8);

    if (version != PMAC_VERSION || (flags & ~PMAC_KNOWN_FLAGS_MASK) != 0u) {
        return PMAC_STATUS_BAD_FORMAT;
    }
    if (plain_size > PMAC_MAX_PLAIN_SIZE) {
        return PMAC_STATUS_BAD_FORMAT;
    }
    if (check_total_size) {
        if (total_size < PMAC_HEADER_SIZE || (total_size - PMAC_HEADER_SIZE) != plain_size) {
            return PMAC_STATUS_BAD_SIZE;
        }
    }

    uint8_t key[PMAC_KEY_SIZE];
    if (!pmac_load_key(key_id, key)) {
        pmac_secure_zero(key, sizeof(key));
        return PMAC_STATUS_UNKNOWN_KEY;
    }

    uint8_t block0[64];
    uint8_t full_tag[16];
    pmac_chacha20_block(key, 0u, raw_hdr + 16, block0);
    pmac_poly1305_mac(block0, raw_hdr, PMAC_HEADER_AUTH_LEN, full_tag);

    int ok = pmac_ct_memeq(full_tag, raw_hdr + 28, PMAC_TAG_SIZE);

    pmac_secure_zero(key, sizeof(key));
    pmac_secure_zero(block0, sizeof(block0));
    pmac_secure_zero(full_tag, sizeof(full_tag));

    if (!ok) {
        return PMAC_STATUS_BAD_TAG;
    }

    out_hdr->version = version;
    out_hdr->flags = flags;
    out_hdr->key_id = key_id;
    out_hdr->plain_size = plain_size;
    memcpy(out_hdr->nonce, raw_hdr + 16, PMAC_NONCE_SIZE);
    memcpy(out_hdr->hdr_tag, raw_hdr + 28, PMAC_TAG_SIZE);
    return PMAC_STATUS_OK;
}

int pmac_decrypt_range(
    const pmac_header_t *hdr,
    uint64_t logical_offset,
    uint8_t *buf,
    size_t len
) {
    if (!hdr) {
        return -1;
    }
    if (len == 0) {
        return 0;
    }

    size_t to_xor = len;
    if ((hdr->flags & PMAC_FLAG_HEAD_ONLY) != 0u) {
        if (logical_offset >= PMAC_HEAD_ENCRYPT_SIZE) {
            return 0;
        }
        uint64_t rem = (uint64_t)PMAC_HEAD_ENCRYPT_SIZE - logical_offset;
        if ((uint64_t)to_xor > rem) {
            to_xor = (size_t)rem;
        }
    }

    uint8_t key[PMAC_KEY_SIZE];
    if (!pmac_load_key(hdr->key_id, key)) {
        pmac_secure_zero(key, sizeof(key));
        return -1;
    }

    int rc = pmac_chacha20_xor_offset(key, hdr->nonce, logical_offset, 1u, buf, to_xor);
    pmac_secure_zero(key, sizeof(key));
    return rc;
}

uint16_t pmac_active_key_id(void) {
    return (uint16_t)PMAC_ACTIVE_KEY_ID;
}

int pmac_is_dev_sample_key(void) {
    return PMAC_IS_DEV_SAMPLE_KEY ? 1 : 0;
}
