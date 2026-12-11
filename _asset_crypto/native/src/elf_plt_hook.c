#define _GNU_SOURCE
#include "elf_plt_hook.h"
#include "pmac_format.h"

#include <elf.h>
#include <errno.h>
#include <link.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <sys/mman.h>
#include <unistd.h>

#if !defined(__LP64__)
#error "elf_plt_hook.c targets 64-bit ELF (arm64-v8a / x86_64)."
#endif

static int match_lib_name(const char *dlpi_name, const char *target) {
    if (!dlpi_name || !dlpi_name[0] || !target || !target[0]) {
        return 0;
    }
    size_t nlen = strlen(dlpi_name);
    size_t tlen = strlen(target);
    if (nlen == tlen) {
        return strcmp(dlpi_name, target) == 0;
    }
    if (nlen > tlen && dlpi_name[nlen - tlen - 1] == '/') {
        return strcmp(dlpi_name + (nlen - tlen), target) == 0;
    }
    return 0;
}

static uintptr_t resolve_dyn_ptr(uintptr_t load_bias, Elf64_Addr d_ptr) {
    if (d_ptr == 0) {
        return 0;
    }
    /* Android Bionic leaves PT_DYNAMIC pointers as ELF relative vaddrs;
     * glibc relocates them in-place to absolute addresses >= load_bias. */
    if (load_bias != 0 && (uintptr_t)d_ptr < load_bias) {
        return load_bias + (uintptr_t)d_ptr;
    }
    return (uintptr_t)d_ptr;
}

/* Parse /proc/self/maps without heap allocation to recover original page prot. */
static int query_page_prot(uintptr_t addr) {
    FILE *fp = fopen("/proc/self/maps", "r");
    if (!fp) {
        return PROT_READ;
    }
    char line[512];
    int prot = PROT_READ;
    while (fgets(line, sizeof(line), fp)) {
        unsigned long long start = 0, end = 0;
        char perms[8] = {0};
        if (sscanf(line, "%llx-%llx %7s", &start, &end, perms) == 3) {
            if (addr >= (uintptr_t)start && addr < (uintptr_t)end) {
                prot = 0;
                if (perms[0] == 'r') prot |= PROT_READ;
                if (perms[1] == 'w') prot |= PROT_WRITE;
                if (perms[2] == 'x') prot |= PROT_EXEC;
                break;
            }
        }
    }
    fclose(fp);
    return prot;
}

static int patch_got_slot(void **slot, void *replacement, void **original_out, size_t page_size) {
    void *cur = __atomic_load_n(slot, __ATOMIC_SEQ_CST);
    if (cur == replacement) {
        return 1; /* Already hooked (idempotent) */
    }

    uintptr_t slot_addr = (uintptr_t)slot;
    uintptr_t page_start = slot_addr & ~(page_size - 1u);
    int orig_prot = query_page_prot(slot_addr);
    int need_mprotect = (orig_prot & PROT_WRITE) == 0;

    if (need_mprotect) {
        if (mprotect((void *)page_start, page_size, orig_prot | PROT_READ | PROT_WRITE) != 0) {
            PMAC_LOGE("mprotect(RW) failed at %p: errno=%d", (void *)page_start, errno);
            return 0;
        }
    }

    if (original_out && *original_out == NULL) {
        *original_out = cur;
    }
    __atomic_store_n(slot, replacement, __ATOMIC_SEQ_CST);

    if (need_mprotect) {
        if (mprotect((void *)page_start, page_size, orig_prot) != 0) {
            PMAC_LOGW("mprotect(restore=%d) failed at %p: errno=%d",
                      orig_prot, (void *)page_start, errno);
        }
    }
    return 1;
}

static int is_supported_reloc_type(uint32_t r_type, int is_plt) {
#if defined(__aarch64__)
    if (is_plt) {
        return r_type == R_AARCH64_JUMP_SLOT;
    }
    return (r_type == R_AARCH64_GLOB_DAT) || (r_type == R_AARCH64_ABS64);
#elif defined(__x86_64__)
    if (is_plt) {
        return r_type == R_X86_64_JUMP_SLOT;
    }
    return (r_type == R_X86_64_GLOB_DAT) || (r_type == R_X86_64_64);
#else
    (void)r_type;
    (void)is_plt;
    return 0;
#endif
}

typedef struct {
    const char              *target;
    const pmac_hook_entry_t *entries;
    size_t                   entry_count;
    size_t                   page_size;
    int                      found;
    int                      status;
    int                      hooked_slots;
} hook_walk_ctx_t;

static void scan_rela_table(
    uintptr_t load_bias,
    const Elf64_Rela *relas,
    size_t byte_size,
    size_t ent_size,
    const Elf64_Sym *symtab,
    const char *strtab,
    int is_plt,
    hook_walk_ctx_t *ctx
) {
    if (!relas || byte_size == 0 || ent_size < sizeof(Elf64_Rela)) {
        return;
    }
    const uint8_t *p = (const uint8_t *)relas;
    const uint8_t *end = p + byte_size;

    for (; p + ent_size <= end; p += ent_size) {
        const Elf64_Rela *r = (const Elf64_Rela *)p;
        uint32_t sym_idx = (uint32_t)ELF64_R_SYM(r->r_info);
        if (sym_idx == 0) {
            continue;
        }
        uint32_t r_type = (uint32_t)ELF64_R_TYPE(r->r_info);
        if (!is_supported_reloc_type(r_type, is_plt)) {
            continue;
        }

        const char *sym_name = strtab + symtab[sym_idx].st_name;
        for (size_t i = 0; i < ctx->entry_count; ++i) {
            if (strcmp(sym_name, ctx->entries[i].symbol_name) == 0) {
                /* Skip ABS64 relocations with non-zero addend (not plain fn pointers). */
                if (!is_plt && r->r_addend != 0) {
                    continue;
                }
                void **slot = (void **)(load_bias + (uintptr_t)r->r_offset);
                if (patch_got_slot(slot, ctx->entries[i].replacement,
                                   ctx->entries[i].original_out, ctx->page_size)) {
                    ctx->hooked_slots += 1;
                }
                break;
            }
        }
    }
}

static int phdr_callback(struct dl_phdr_info *info, size_t size, void *data) {
    (void)size;
    hook_walk_ctx_t *ctx = (hook_walk_ctx_t *)data;
    if (!match_lib_name(info->dlpi_name, ctx->target)) {
        return 0;
    }

    ctx->found = 1;
    uintptr_t load_bias = (uintptr_t)info->dlpi_addr;
    const Elf64_Dyn *dyn = NULL;

    for (Elf64_Half i = 0; i < info->dlpi_phnum; ++i) {
        if (info->dlpi_phdr[i].p_type == PT_DYNAMIC) {
            dyn = (const Elf64_Dyn *)(load_bias + (uintptr_t)info->dlpi_phdr[i].p_vaddr);
            break;
        }
    }
    if (!dyn) {
        ctx->status = -2;
        return 1;
    }

    const char *strtab = NULL;
    const Elf64_Sym *symtab = NULL;
    const Elf64_Rela *jmprel = NULL;
    size_t pltrelsz = 0;
    int pltrel_type = 0;
    const Elf64_Rela *rela = NULL;
    size_t relasz = 0;
    size_t relaent = sizeof(Elf64_Rela);

    for (const Elf64_Dyn *d = dyn; d->d_tag != DT_NULL; ++d) {
        switch (d->d_tag) {
            case DT_STRTAB:   strtab = (const char *)resolve_dyn_ptr(load_bias, d->d_un.d_ptr); break;
            case DT_SYMTAB:   symtab = (const Elf64_Sym *)resolve_dyn_ptr(load_bias, d->d_un.d_ptr); break;
            case DT_JMPREL:   jmprel = (const Elf64_Rela *)resolve_dyn_ptr(load_bias, d->d_un.d_ptr); break;
            case DT_PLTRELSZ: pltrelsz = (size_t)d->d_un.d_val; break;
            case DT_PLTREL:   pltrel_type = (int)d->d_un.d_val; break;
            case DT_RELA:     rela = (const Elf64_Rela *)resolve_dyn_ptr(load_bias, d->d_un.d_ptr); break;
            case DT_RELASZ:   relasz = (size_t)d->d_un.d_val; break;
            case DT_RELAENT:  relaent = (size_t)d->d_un.d_val; break;
            default: break;
        }
    }

    if (!strtab || !symtab) {
        ctx->status = -2;
        return 1;
    }

    if (jmprel && pltrelsz > 0 && pltrel_type == DT_RELA) {
        scan_rela_table(load_bias, jmprel, pltrelsz, sizeof(Elf64_Rela), symtab, strtab, 1, ctx);
    }
    if (rela && relasz > 0) {
        scan_rela_table(load_bias, rela, relasz, relaent, symtab, strtab, 0, ctx);
    }

    ctx->status = 0;
    return 1;
}

int pmac_elf_hook_library(
    const char *lib_basename,
    const pmac_hook_entry_t *entries,
    size_t entry_count
) {
    if (!lib_basename || !entries || entry_count == 0) {
        return -1;
    }
    long ps = sysconf(_SC_PAGESIZE);
    size_t page_size = (ps > 0) ? (size_t)ps : 4096u;

    hook_walk_ctx_t ctx;
    memset(&ctx, 0, sizeof(ctx));
    ctx.target = lib_basename;
    ctx.entries = entries;
    ctx.entry_count = entry_count;
    ctx.page_size = page_size;
    ctx.status = -1;

    dl_iterate_phdr(phdr_callback, &ctx);
    if (!ctx.found) {
        return -1;
    }
    if (ctx.status < 0) {
        return ctx.status;
    }
    return ctx.hooked_slots;
}
