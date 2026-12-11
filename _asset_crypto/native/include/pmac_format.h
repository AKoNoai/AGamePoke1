#ifndef PMAC_FORMAT_H
#define PMAC_FORMAT_H

#include <stddef.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

#define PMAC_MAGIC_0            'P'
#define PMAC_MAGIC_1            'M'
#define PMAC_MAGIC_2            'A'
#define PMAC_MAGIC_3            'C'

#define PMAC_VERSION            1u
#define PMAC_HEADER_SIZE        40u
#define PMAC_HEADER_AUTH_LEN    28u
#define PMAC_TAG_SIZE           12u
#define PMAC_NONCE_SIZE         12u
#define PMAC_KEY_SIZE           32u

#define PMAC_FLAG_FULL          0x00u
#define PMAC_FLAG_HEAD_ONLY     0x01u
#define PMAC_KNOWN_FLAGS_MASK   PMAC_FLAG_HEAD_ONLY
#define PMAC_HEAD_ENCRYPT_SIZE  16384u

/* (2^32 - 1) * 64 bytes (~256 GiB) */
#define PMAC_MAX_PLAIN_SIZE     (UINT64_C(0xFFFFFFFF) * UINT64_C(64))

#ifndef PMAC_TARGET_LIB
#define PMAC_TARGET_LIB "libKRgTbxlWh.so"
#endif

#if defined(__GNUC__) || defined(__clang__)
#define PMAC_EXPORT __attribute__((visibility("default")))
#else
#define PMAC_EXPORT
#endif

typedef enum {
    PMAC_STATUS_NOT_PMAC    =  0,
    PMAC_STATUS_OK          =  1,
    PMAC_STATUS_BAD_FORMAT  = -1,
    PMAC_STATUS_UNKNOWN_KEY = -2,
    PMAC_STATUS_BAD_TAG     = -3,
    PMAC_STATUS_BAD_SIZE    = -4
} pmac_status_t;

typedef struct {
    uint8_t  version;
    uint8_t  flags;
    uint16_t key_id;
    uint64_t plain_size;
    uint8_t  nonce[PMAC_NONCE_SIZE];
    uint8_t  hdr_tag[PMAC_TAG_SIZE];
} pmac_header_t;

#ifdef __ANDROID__
#include <android/log.h>
#define PMAC_LOG_TAG "PokeMewAC"
#ifdef PMAC_SILENT_LOG
#define PMAC_LOGI(...) ((void)0)
#else
#define PMAC_LOGI(...) __android_log_print(ANDROID_LOG_INFO,  PMAC_LOG_TAG, __VA_ARGS__)
#endif
#define PMAC_LOGW(...) __android_log_print(ANDROID_LOG_WARN,  PMAC_LOG_TAG, __VA_ARGS__)
#define PMAC_LOGE(...) __android_log_print(ANDROID_LOG_ERROR, PMAC_LOG_TAG, __VA_ARGS__)
#else
#include <stdio.h>
#ifdef PMAC_SILENT_LOG
#define PMAC_LOGI(...) ((void)0)
#else
#define PMAC_LOGI(...) do { fprintf(stderr, "[PMAC I] " __VA_ARGS__); fputc('\n', stderr); } while (0)
#endif
#define PMAC_LOGW(...) do { fprintf(stderr, "[PMAC W] " __VA_ARGS__); fputc('\n', stderr); } while (0)
#define PMAC_LOGE(...) do { fprintf(stderr, "[PMAC E] " __VA_ARGS__); fputc('\n', stderr); } while (0)
#endif

#ifdef __cplusplus
}
#endif

#endif /* PMAC_FORMAT_H */
