#ifndef PMAC_CONTAINER_H
#define PMAC_CONTAINER_H

#include <stddef.h>
#include <stdint.h>
#include "pmac_format.h"

#ifdef __cplusplus
extern "C" {
#endif

/*
 * Inspect and authenticate a 40-byte PMAC header against the embedded keyring.
 * If `check_total_size` is non-zero, also verifies `total_size == 40 + plain_size`.
 */
pmac_status_t pmac_parse_and_verify(
    const uint8_t raw_hdr[PMAC_HEADER_SIZE],
    uint64_t total_size,
    int check_total_size,
    pmac_header_t *out_hdr
);

/*
 * Decrypt `[logical_offset, logical_offset + len)` in-place using the header's
 * key_id, nonce, and flags (Full or Head-16KiB).
 * Returns 0 on success, -1 on missing key or counter overflow.
 */
int pmac_decrypt_range(
    const pmac_header_t *hdr,
    uint64_t logical_offset,
    uint8_t *buf,
    size_t len
);

uint16_t pmac_active_key_id(void);
int      pmac_is_dev_sample_key(void);

#ifdef __cplusplus
}
#endif

#endif /* PMAC_CONTAINER_H */
