#ifndef PMAC_ELF_PLT_HOOK_H
#define PMAC_ELF_PLT_HOOK_H

#include <stddef.h>

#ifdef __cplusplus
extern "C" {
#endif

typedef struct {
    const char *symbol_name;
    void       *replacement;
    void      **original_out; /* Optional; filled with previous GOT value once */
} pmac_hook_entry_t;

/*
 * Patch `.rela.plt` (JUMP_SLOT) and `.rela.dyn` (GLOB_DAT / ABS64) entries of
 * a loaded shared object whose path matches `lib_basename` (exact or "/<name>").
 *
 * Returns:
 *   >= 0 : number of relocation slots matched (patched or already patched)
 *   -1   : target library not currently mapped in process
 *   -2   : target library found but missing valid PT_DYNAMIC / relocation tables
 */
int pmac_elf_hook_library(
    const char *lib_basename,
    const pmac_hook_entry_t *entries,
    size_t entry_count
);

#ifdef __cplusplus
}
#endif

#endif /* PMAC_ELF_PLT_HOOK_H */
