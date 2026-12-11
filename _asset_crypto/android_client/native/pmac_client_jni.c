/*
 * Standalone JNI bridge for MyPokeMew Android Client (com.mygame.pokemew).
 * Reuses the exact same RFC 8439 ChaCha20+Poly1305 & PMAC v1 container +
 * obfuscated dual-key keyring (pmac_key_gen.h) as the Patch/CDN server.
 */

#include "pmac_container.h"
#include "pmac_format.h"

#include <jni.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

PMAC_EXPORT jint JNICALL
Java_com_mygame_pokemew_PmacBridge_nativeGetActiveKeyId(JNIEnv *env, jclass clazz) {
    (void)env;
    (void)clazz;
    return (jint)pmac_active_key_id();
}

PMAC_EXPORT jboolean JNICALL
Java_com_mygame_pokemew_PmacBridge_nativeIsDevKey(JNIEnv *env, jclass clazz) {
    (void)env;
    (void)clazz;
    return pmac_is_dev_sample_key() ? JNI_TRUE : JNI_FALSE;
}

/*
 * Verify 40-byte PMAC v1 header + Poly1305 MAC against embedded keyring.
 * Returns a JSON string with verification metadata.
 */
PMAC_EXPORT jstring JNICALL
Java_com_mygame_pokemew_PmacBridge_nativeInspectHeader(JNIEnv *env, jclass clazz, jbyteArray jdata) {
    (void)clazz;
    char buf[256];
    if (!jdata) {
        snprintf(buf, sizeof(buf), "{\"ok\":false,\"status\":-10,\"error\":\"null_buffer\"}");
        return (*env)->NewStringUTF(env, buf);
    }

    jsize len = (*env)->GetArrayLength(env, jdata);
    if (len < (jsize)PMAC_HEADER_SIZE) {
        snprintf(buf, sizeof(buf), "{\"ok\":false,\"status\":0,\"error\":\"too_short\",\"len\":%d}", (int)len);
        return (*env)->NewStringUTF(env, buf);
    }

    uint8_t raw[PMAC_HEADER_SIZE];
    (*env)->GetByteArrayRegion(env, jdata, 0, (jsize)PMAC_HEADER_SIZE, (jbyte *)raw);
    if ((*env)->ExceptionCheck(env)) {
        return NULL;
    }

    pmac_header_t hdr;
    memset(&hdr, 0, sizeof(hdr));
    pmac_status_t st = pmac_parse_and_verify(raw, (uint64_t)len, 1, &hdr);
    if (st != PMAC_STATUS_OK) {
        snprintf(buf, sizeof(buf), "{\"ok\":false,\"status\":%d,\"len\":%d}", (int)st, (int)len);
        return (*env)->NewStringUTF(env, buf);
    }

    const char *mode = (hdr.flags & PMAC_FLAG_HEAD_ONLY) ? "head-16k" : "full";
    snprintf(
        buf,
        sizeof(buf),
        "{\"ok\":true,\"status\":1,\"version\":%u,\"key_id\":%u,\"flags\":%u,\"mode\":\"%s\",\"plain_size\":%llu}",
        (unsigned)hdr.version,
        (unsigned)hdr.key_id,
        (unsigned)hdr.flags,
        mode,
        (unsigned long long)hdr.plain_size
    );
    return (*env)->NewStringUTF(env, buf);
}

/*
 * Verify Poly1305 header tag and decrypt a full PMAC v1 payload in C11.
 * Returns decrypted bytes on success, or NULL if verification/decryption fails.
 */
PMAC_EXPORT jbyteArray JNICALL
Java_com_mygame_pokemew_PmacBridge_nativeDecryptBytes(JNIEnv *env, jclass clazz, jbyteArray jdata) {
    (void)clazz;
    if (!jdata) {
        return NULL;
    }

    jsize len = (*env)->GetArrayLength(env, jdata);
    if (len < (jsize)PMAC_HEADER_SIZE) {
        return NULL;
    }

    uint8_t raw[PMAC_HEADER_SIZE];
    (*env)->GetByteArrayRegion(env, jdata, 0, (jsize)PMAC_HEADER_SIZE, (jbyte *)raw);
    if ((*env)->ExceptionCheck(env)) {
        return NULL;
    }

    pmac_header_t hdr;
    pmac_status_t st = pmac_parse_and_verify(raw, (uint64_t)len, 1, &hdr);
    if (st != PMAC_STATUS_OK) {
        PMAC_LOGE("PmacBridge nativeDecryptBytes verify failed: status=%d len=%d", (int)st, (int)len);
        return NULL;
    }

    if (hdr.plain_size > (uint64_t)INT32_MAX) {
        return NULL;
    }
    jsize plain_len = (jsize)hdr.plain_size;
    jbyteArray out = (*env)->NewByteArray(env, plain_len);
    if (!out) {
        return NULL;
    }
    if (plain_len == 0) {
        return out;
    }

    uint8_t *tmp = (uint8_t *)malloc((size_t)plain_len);
    if (!tmp) {
        return NULL;
    }

    (*env)->GetByteArrayRegion(env, jdata, (jsize)PMAC_HEADER_SIZE, plain_len, (jbyte *)tmp);
    if ((*env)->ExceptionCheck(env)) {
        free(tmp);
        return NULL;
    }

    if (pmac_decrypt_range(&hdr, 0u, tmp, (size_t)plain_len) != 0) {
        free(tmp);
        return NULL;
    }

    (*env)->SetByteArrayRegion(env, out, 0, plain_len, (const jbyte *)tmp);
    free(tmp);
    return out;
}
