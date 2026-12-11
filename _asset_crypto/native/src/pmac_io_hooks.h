#ifndef PMAC_IO_HOOKS_H
#define PMAC_IO_HOOKS_H

#ifdef __cplusplus
extern "C" {
#endif

/*
 * Install PLT/GOT I/O decryption hooks on `target_lib` (or PMAC_TARGET_LIB when NULL).
 * Idempotent & thread-safe. Returns number of hooked slots (>= 0) or < 0 if not mapped yet.
 */
int pmac_install_hooks(const char *target_lib);

/* Returns 1 if hooks have been successfully installed at least once. */
int pmac_is_hooked(void);

/*
 * Per-thread raw bypass toggle. When enabled on the calling thread, `open`, `stat`,
 * `fopen`, and `AAsset_openFileDescriptor` pass through raw encrypted bytes without
 * decrypting (useful if a native routine verifies on-disk encrypted MD5/size).
 */
void pmac_set_raw_bypass(int enabled);
int  pmac_is_raw_bypass(void);

#ifdef __cplusplus
}
#endif

#endif /* PMAC_IO_HOOKS_H */
