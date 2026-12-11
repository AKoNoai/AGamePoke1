#include "pmac_container.h"
#include "pmac_format.h"
#include "pmac_io_hooks.h"

#include <jni.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

__attribute__((constructor))
static void pmac_auto_ctor(void) {
    (void)pmac_install_hooks(NULL);
}

PMAC_EXPORT jint JNICALL JNI_OnLoad(JavaVM *vm, void *reserved) {
    (void)vm;
    (void)reserved;
    (void)pmac_install_hooks(NULL);
    return JNI_VERSION_1_6;
}

PMAC_EXPORT jboolean JNICALL
Java_com_pokemew_crypto_AssetCrypto_nativeInit(JNIEnv *env, jclass clazz) {
    (void)env;
    (void)clazz;
    return (pmac_install_hooks(NULL) > 0) ? JNI_TRUE : JNI_FALSE;
}

PMAC_EXPORT jboolean JNICALL
Java_com_pokemew_crypto_AssetCrypto_nativeInitForLib(JNIEnv *env, jclass clazz, jstring jlib) {
    (void)clazz;
    if (!jlib) {
        return (pmac_install_hooks(NULL) > 0) ? JNI_TRUE : JNI_FALSE;
    }
    const char *lib = (*env)->GetStringUTFChars(env, jlib, NULL);
    if (!lib) {
        return JNI_FALSE;
    }
    int rc = pmac_install_hooks(lib);
    (*env)->ReleaseStringUTFChars(env, jlib, lib);
    return (rc > 0) ? JNI_TRUE : JNI_FALSE;
}

PMAC_EXPORT jboolean JNICALL
Java_com_pokemew_crypto_AssetCrypto_nativeIsHooked(JNIEnv *env, jclass clazz) {
    (void)env;
    (void)clazz;
    return pmac_is_hooked() ? JNI_TRUE : JNI_FALSE;
}

PMAC_EXPORT jboolean JNICALL
Java_com_pokemew_crypto_AssetCrypto_nativeIsEncrypted(JNIEnv *env, jclass clazz, jbyteArray jdata) {
    (void)clazz;
    if (!jdata) {
        return JNI_FALSE;
    }
    jsize len = (*env)->GetArrayLength(env, jdata);
    if (len < (jsize)PMAC_HEADER_SIZE) {
        return JNI_FALSE;
    }
    uint8_t raw[PMAC_HEADER_SIZE];
    (*env)->GetByteArrayRegion(env, jdata, 0, (jsize)PMAC_HEADER_SIZE, (jbyte *)raw);
    if ((*env)->ExceptionCheck(env)) {
        return JNI_FALSE;
    }
    pmac_header_t hdr;
    pmac_status_t st = pmac_parse_and_verify(raw, (uint64_t)len, 1, &hdr);
    return (st == PMAC_STATUS_OK) ? JNI_TRUE : JNI_FALSE;
}

/*
 * Decrypts a PMAC v1 byte[] buffer.
 * - If input is plaintext (does not start with "PMAC"), returns `jdata` unchanged.
 * - If input is valid PMAC, returns a new byte[] containing the decrypted payload.
 * - If input starts with "PMAC" but fails size/key/Poly1305 check, returns NULL.
 */
PMAC_EXPORT jbyteArray JNICALL
Java_com_pokemew_crypto_AssetCrypto_nativeDecryptBytes(JNIEnv *env, jclass clazz, jbyteArray jdata) {
    (void)clazz;
    if (!jdata) {
        return NULL;
    }
    jsize len = (*env)->GetArrayLength(env, jdata);
    if (len < (jsize)PMAC_HEADER_SIZE) {
        return jdata; /* Plaintext passthrough */
    }

    uint8_t raw[PMAC_HEADER_SIZE];
    (*env)->GetByteArrayRegion(env, jdata, 0, (jsize)PMAC_HEADER_SIZE, (jbyte *)raw);
    if ((*env)->ExceptionCheck(env)) {
        return NULL;
    }

    pmac_header_t hdr;
    pmac_status_t st = pmac_parse_and_verify(raw, (uint64_t)len, 1, &hdr);
    if (st == PMAC_STATUS_NOT_PMAC) {
        return jdata; /* Plaintext passthrough */
    }
    if (st != PMAC_STATUS_OK) {
        PMAC_LOGE("JNI nativeDecryptBytes failed: status=%d len=%d", (int)st, (int)len);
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
        PMAC_LOGE("JNI nativeDecryptBytes OOM (%d bytes)", (int)plain_len);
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

PMAC_EXPORT void JNICALL
Java_com_pokemew_crypto_AssetCrypto_nativeSetRawBypass(JNIEnv *env, jclass clazz, jboolean enabled) {
    (void)env;
    (void)clazz;
    pmac_set_raw_bypass(enabled == JNI_TRUE ? 1 : 0);
}

PMAC_EXPORT jint JNICALL
Java_com_pokemew_crypto_AssetCrypto_nativeGetActiveKeyId(JNIEnv *env, jclass clazz) {
    (void)env;
    (void)clazz;
    return (jint)pmac_active_key_id();
}

PMAC_EXPORT jboolean JNICALL
Java_com_pokemew_crypto_AssetCrypto_nativeIsDevKey(JNIEnv *env, jclass clazz) {
    (void)env;
    (void)clazz;
    return pmac_is_dev_sample_key() ? JNI_TRUE : JNI_FALSE;
}
