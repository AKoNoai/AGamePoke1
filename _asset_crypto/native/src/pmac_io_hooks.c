#define _GNU_SOURCE
#define _DEFAULT_SOURCE
#include "pmac_io_hooks.h"
#include "chacha20_poly1305.h"
#include "elf_plt_hook.h"
#include "pmac_container.h"
#include "pmac_format.h"

#include <errno.h>
#include <fcntl.h>
#include <limits.h>
#include <pthread.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <strings.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <sys/types.h>
#include <unistd.h>

#ifdef __ANDROID__
#include <android/asset_manager.h>
#endif

/* -------------------------------------------------------------------------- */
/* Thread-local raw bypass flag                                               */
/* -------------------------------------------------------------------------- */

static _Thread_local int t_raw_bypass_depth = 0;

void pmac_set_raw_bypass(int enabled) {
    if (enabled) {
        t_raw_bypass_depth += 1;
    } else if (t_raw_bypass_depth > 0) {
        t_raw_bypass_depth -= 1;
    }
}

int pmac_is_raw_bypass(void) {
    return t_raw_bypass_depth > 0;
}

/* -------------------------------------------------------------------------- */
/* Fast path filter (skip OS virtual filesystems & binaries)                  */
/* -------------------------------------------------------------------------- */

static int has_prefix(const char *s, const char *prefix) {
    return strncmp(s, prefix, strlen(prefix)) == 0;
}

static int has_suffix_ci(const char *s, size_t slen, const char *suffix) {
    size_t xlen = strlen(suffix);
    if (slen < xlen) {
        return 0;
    }
    return strcasecmp(s + (slen - xlen), suffix) == 0;
}

static int pmac_should_skip_path(const char *path) {
    if (!path || path[0] == '\0') {
        return 1;
    }
    if (has_prefix(path, "/proc/") ||
        has_prefix(path, "/sys/") ||
        has_prefix(path, "/dev/") ||
        has_prefix(path, "/system/") ||
        has_prefix(path, "/vendor/") ||
        has_prefix(path, "/apex/") ||
        has_prefix(path, "/product/") ||
        has_prefix(path, "/odm/")) {
        return 1;
    }

    size_t len = strlen(path);
    static const char *const k_skip_exts[] = {
        ".so", ".dex", ".vdex", ".odex", ".oat", ".art",
        ".apk", ".jar", ".zip", ".prof", ".profm",
        ".db", ".db-wal", ".db-shm", ".db-journal", ".sqlite",
        ".lock", ".lck"
    };
    for (size_t i = 0; i < sizeof(k_skip_exts) / sizeof(k_skip_exts[0]); ++i) {
        if (has_suffix_ci(path, len, k_skip_exts[i])) {
            return 1;
        }
    }
    return 0;
}

static int is_readonly_fopen_mode(const char *mode) {
    if (!mode || mode[0] != 'r') {
        return 0;
    }
    for (const char *p = mode; *p != '\0'; ++p) {
        if (*p == '+' || *p == 'w' || *p == 'a') {
            return 0;
        }
    }
    return 1;
}

/* -------------------------------------------------------------------------- */
/* Striped-lock FD tracking table (O(1) for fd < 4096 + overflow chain)       */
/* -------------------------------------------------------------------------- */

#define PMAC_FAST_FD_MAX  4096
#define PMAC_FD_BUCKETS   64

typedef struct {
    uint8_t       active;
    uint8_t       is_asset_slice; /* 1 if opened via AAsset_openFileDescriptor */
    uint64_t      base_offset;    /* File offset of ciphertext byte 0 */
    uint64_t      logical_pos;    /* Current logical plaintext pos (regular files) */
    pmac_header_t hdr;
} pmac_fd_entry_t;

typedef struct pmac_fd_node {
    int                  fd;
    pmac_fd_entry_t      entry;
    struct pmac_fd_node *next;
} pmac_fd_node_t;

static pthread_mutex_t g_fd_locks[PMAC_FD_BUCKETS];
static pmac_fd_entry_t g_fast_fds[PMAC_FAST_FD_MAX];
static pmac_fd_node_t *g_overflow_fds[PMAC_FD_BUCKETS];
static pthread_once_t  g_locks_once = PTHREAD_ONCE_INIT;

static void init_fd_locks(void) {
    for (int i = 0; i < PMAC_FD_BUCKETS; ++i) {
        pthread_mutex_init(&g_fd_locks[i], NULL);
    }
}

static inline int fd_bucket(int fd) {
    return (int)((unsigned int)fd & (PMAC_FD_BUCKETS - 1u));
}

static pmac_fd_entry_t *fd_find_locked(int fd) {
    if (fd < 0) {
        return NULL;
    }
    if (fd < PMAC_FAST_FD_MAX) {
        return g_fast_fds[fd].active ? &g_fast_fds[fd] : NULL;
    }
    int b = fd_bucket(fd);
    for (pmac_fd_node_t *n = g_overflow_fds[b]; n != NULL; n = n->next) {
        if (n->fd == fd) {
            return &n->entry;
        }
    }
    return NULL;
}

static void fd_track(int fd, const pmac_fd_entry_t *in_entry) {
    if (fd < 0 || !in_entry) {
        return;
    }
    pthread_once(&g_locks_once, init_fd_locks);
    int b = fd_bucket(fd);
    pthread_mutex_lock(&g_fd_locks[b]);
    if (fd < PMAC_FAST_FD_MAX) {
        g_fast_fds[fd] = *in_entry;
        g_fast_fds[fd].active = 1;
    } else {
        pmac_fd_node_t *found = NULL;
        for (pmac_fd_node_t *n = g_overflow_fds[b]; n != NULL; n = n->next) {
            if (n->fd == fd) {
                found = n;
                break;
            }
        }
        if (found) {
            found->entry = *in_entry;
            found->entry.active = 1;
        } else {
            pmac_fd_node_t *node = (pmac_fd_node_t *)malloc(sizeof(pmac_fd_node_t));
            if (node) {
                node->fd = fd;
                node->entry = *in_entry;
                node->entry.active = 1;
                node->next = g_overflow_fds[b];
                g_overflow_fds[b] = node;
            }
        }
    }
    pthread_mutex_unlock(&g_fd_locks[b]);
}

static void fd_untrack(int fd) {
    if (fd < 0) {
        return;
    }
    pthread_once(&g_locks_once, init_fd_locks);
    int b = fd_bucket(fd);
    pthread_mutex_lock(&g_fd_locks[b]);
    if (fd < PMAC_FAST_FD_MAX) {
        if (g_fast_fds[fd].active) {
            memset(&g_fast_fds[fd], 0, sizeof(g_fast_fds[fd]));
        }
    } else {
        pmac_fd_node_t **pp = &g_overflow_fds[b];
        while (*pp) {
            if ((*pp)->fd == fd) {
                pmac_fd_node_t *dead = *pp;
                *pp = dead->next;
                free(dead);
                break;
            }
            pp = &(*pp)->next;
        }
    }
    pthread_mutex_unlock(&g_fd_locks[b]);
}

static int fd_clone_entry(int src_fd, int dst_fd) {
    if (src_fd < 0 || dst_fd < 0 || src_fd == dst_fd) {
        return 0;
    }
    pthread_once(&g_locks_once, init_fd_locks);
    pmac_fd_entry_t copy;
    int has = 0;

    int sb = fd_bucket(src_fd);
    pthread_mutex_lock(&g_fd_locks[sb]);
    pmac_fd_entry_t *e = fd_find_locked(src_fd);
    if (e) {
        copy = *e;
        has = 1;
    }
    pthread_mutex_unlock(&g_fd_locks[sb]);

    if (has) {
        fd_track(dst_fd, &copy);
    } else {
        fd_untrack(dst_fd);
    }
    return has;
}

/* -------------------------------------------------------------------------- */
/* Helpers to read full header with pread() without altering fd offset        */
/* -------------------------------------------------------------------------- */

static ssize_t pread_exact(int fd, void *buf, size_t count, off_t offset) {
    uint8_t *p = (uint8_t *)buf;
    size_t done = 0;
    while (done < count) {
        ssize_t n = pread(fd, p + done, count - done, offset + (off_t)done);
        if (n < 0) {
            if (errno == EINTR) {
                continue;
            }
            return -1;
        }
        if (n == 0) {
            break;
        }
        done += (size_t)n;
    }
    return (ssize_t)done;
}

static pmac_status_t probe_fd_header(
    int fd,
    off_t slice_start,
    uint64_t slice_len,
    const char *label,
    pmac_header_t *out_hdr
) {
    if (slice_len < PMAC_HEADER_SIZE) {
        return PMAC_STATUS_NOT_PMAC;
    }
    uint8_t raw[PMAC_HEADER_SIZE];
    ssize_t got = pread_exact(fd, raw, sizeof(raw), slice_start);
    if (got != (ssize_t)sizeof(raw)) {
        return PMAC_STATUS_NOT_PMAC;
    }
    pmac_status_t st = pmac_parse_and_verify(raw, slice_len, 1, out_hdr);
    if (st == PMAC_STATUS_UNKNOWN_KEY || st == PMAC_STATUS_BAD_TAG) {
        uint16_t kid = (uint16_t)((uint16_t)raw[6] | ((uint16_t)raw[7] << 8));
        PMAC_LOGW("PMAC verify failed (status=%d, key_id=%u) for %s",
                  (int)st, (unsigned)kid, label ? label : "<fd>");
    } else if (st == PMAC_STATUS_BAD_SIZE || st == PMAC_STATUS_BAD_FORMAT) {
        PMAC_LOGW("PMAC header invalid (status=%d, size=%llu) for %s",
                  (int)st, (unsigned long long)slice_len, label ? label : "<fd>");
    }
    return st;
}

/* -------------------------------------------------------------------------- */
/* POSIX FD Hooks                                                             */
/* Note: Calling libc `open`, `read`, etc. inside libpm_asset.so uses OUR OWN */
/* GOT, NOT libKRgTbxlWh.so's GOT, so there is zero recursion and no risk of  */
/* jumping through a lazy PLT stub.                                           */
/* -------------------------------------------------------------------------- */

static int hook_open(const char *path, int flags, ...) {
    int has_mode = (flags & O_CREAT) != 0;
#ifdef O_TMPFILE
    if ((flags & O_TMPFILE) == O_TMPFILE) {
        has_mode = 1;
    }
#endif
    int fd;
    if (has_mode) {
        va_list ap;
        va_start(ap, flags);
        mode_t mode = (mode_t)va_arg(ap, int);
        va_end(ap);
        fd = open(path, flags, mode);
    } else {
        fd = open(path, flags);
    }

    if (fd < 0) {
        return fd;
    }

    /* Always clear any stale entry if the fd number was closed externally. */
    fd_untrack(fd);

    if (pmac_is_raw_bypass()) {
        return fd;
    }

    /* Only decrypt strictly read-only opens. */
    if ((flags & O_ACCMODE) != O_RDONLY ||
        (flags & (O_CREAT | O_TRUNC | O_APPEND)) != 0) {
        return fd;
    }
    if (pmac_should_skip_path(path)) {
        return fd;
    }

    struct stat st;
    if (fstat(fd, &st) != 0 || !S_ISREG(st.st_mode) || st.st_size < (off_t)PMAC_HEADER_SIZE) {
        return fd;
    }

    pmac_header_t hdr;
    if (probe_fd_header(fd, 0, (uint64_t)st.st_size, path, &hdr) == PMAC_STATUS_OK) {
        pmac_fd_entry_t entry;
        memset(&entry, 0, sizeof(entry));
        entry.active = 1;
        entry.is_asset_slice = 0;
        entry.base_offset = PMAC_HEADER_SIZE;
        entry.logical_pos = 0;
        entry.hdr = hdr;
        fd_track(fd, &entry);
        (void)lseek(fd, (off_t)PMAC_HEADER_SIZE, SEEK_SET);
    }
    return fd;
}

static int hook_close(int fd) {
    /* Clear tracking BEFORE closing so another thread reusing `fd` cannot race. */
    fd_untrack(fd);
    return close(fd);
}

static ssize_t hook_read(int fd, void *buf, size_t count) {
    if (fd < 0 || !buf) {
        return read(fd, buf, count);
    }
    pthread_once(&g_locks_once, init_fd_locks);
    int b = fd_bucket(fd);
    pthread_mutex_lock(&g_fd_locks[b]);

    pmac_fd_entry_t *e = fd_find_locked(fd);
    if (!e) {
        pthread_mutex_unlock(&g_fd_locks[b]);
        return read(fd, buf, count);
    }

    if (count == 0) {
        pthread_mutex_unlock(&g_fd_locks[b]);
        return 0;
    }

    if (e->is_asset_slice) {
        /* Caller seeks using absolute APK offsets >= base_offset. */
        off_t cur = lseek(fd, 0, SEEK_CUR);
        if (cur < 0 ||
            (uint64_t)cur < e->base_offset ||
            (uint64_t)cur >= e->base_offset + e->hdr.plain_size) {
            pthread_mutex_unlock(&g_fd_locks[b]);
            return read(fd, buf, count);
        }
        uint64_t logical_off = (uint64_t)cur - e->base_offset;
        uint64_t avail = e->hdr.plain_size - logical_off;
        size_t to_read = ((uint64_t)count < avail) ? count : (size_t)avail;
        pmac_header_t hdr_copy = e->hdr;
        ssize_t n = read(fd, buf, to_read);
        pthread_mutex_unlock(&g_fd_locks[b]);

        if (n > 0) {
            if (pmac_decrypt_range(&hdr_copy, logical_off, (uint8_t *)buf, (size_t)n) != 0) {
                errno = EIO;
                return -1;
            }
        }
        return n;
    }

    /* Regular file: use tracked logical_pos + pread(), then sync kernel offset. */
    if (e->logical_pos >= e->hdr.plain_size) {
        pthread_mutex_unlock(&g_fd_locks[b]);
        return 0;
    }
    uint64_t avail = e->hdr.plain_size - e->logical_pos;
    size_t to_read = ((uint64_t)count < avail) ? count : (size_t)avail;
    uint64_t read_off = e->logical_pos;
    off_t phys_off = (off_t)(e->base_offset + read_off);

    ssize_t n = pread(fd, buf, to_read, phys_off);
    if (n > 0) {
        pmac_header_t hdr_copy = e->hdr;
        e->logical_pos = read_off + (uint64_t)n;
        (void)lseek(fd, (off_t)(e->base_offset + e->logical_pos), SEEK_SET);
        pthread_mutex_unlock(&g_fd_locks[b]);

        if (pmac_decrypt_range(&hdr_copy, read_off, (uint8_t *)buf, (size_t)n) != 0) {
            errno = EIO;
            return -1;
        }
        return n;
    }

    pthread_mutex_unlock(&g_fd_locks[b]);
    return n;
}

static off_t hook_lseek(int fd, off_t offset, int whence) {
    if (fd < 0) {
        return lseek(fd, offset, whence);
    }
    pthread_once(&g_locks_once, init_fd_locks);
    int b = fd_bucket(fd);
    pthread_mutex_lock(&g_fd_locks[b]);

    pmac_fd_entry_t *e = fd_find_locked(fd);
    if (!e || e->is_asset_slice) {
        pthread_mutex_unlock(&g_fd_locks[b]);
        return lseek(fd, offset, whence);
    }

    int64_t base;
    switch (whence) {
        case SEEK_SET: base = 0; break;
        case SEEK_CUR: base = (int64_t)e->logical_pos; break;
        case SEEK_END: base = (int64_t)e->hdr.plain_size; break;
        default:
            pthread_mutex_unlock(&g_fd_locks[b]);
            errno = EINVAL;
            return (off_t)-1;
    }

    int64_t rel = (int64_t)offset;
    if (base < 0 ||
        (rel > 0 && base > INT64_MAX - rel) ||
        (rel < 0 && rel < -base)) {
        pthread_mutex_unlock(&g_fd_locks[b]);
        errno = EINVAL;
        return (off_t)-1;
    }
    int64_t target = base + rel;
    if (target < 0 || (uint64_t)target > (uint64_t)INT64_MAX - e->base_offset) {
        pthread_mutex_unlock(&g_fd_locks[b]);
        errno = EINVAL;
        return (off_t)-1;
    }

    off_t phys = lseek(fd, (off_t)(e->base_offset + (uint64_t)target), SEEK_SET);
    if (phys == (off_t)-1) {
        pthread_mutex_unlock(&g_fd_locks[b]);
        return (off_t)-1;
    }
    e->logical_pos = (uint64_t)target;
    pthread_mutex_unlock(&g_fd_locks[b]);
    return (off_t)target;
}

static int hook_fstat(int fd, struct stat *st) {
    int rc = fstat(fd, st);
    if (rc != 0 || !st || fd < 0) {
        return rc;
    }
    pthread_once(&g_locks_once, init_fd_locks);
    int b = fd_bucket(fd);
    pthread_mutex_lock(&g_fd_locks[b]);
    pmac_fd_entry_t *e = fd_find_locked(fd);
    if (e && !e->is_asset_slice) {
        st->st_size = (off_t)e->hdr.plain_size;
    }
    pthread_mutex_unlock(&g_fd_locks[b]);
    return 0;
}

static int hook_stat(const char *path, struct stat *st) {
    int rc = stat(path, st);
    if (rc != 0 || !st || pmac_is_raw_bypass()) {
        return rc;
    }
    if (!S_ISREG(st->st_mode) || st->st_size < (off_t)PMAC_HEADER_SIZE) {
        return 0;
    }
    if (pmac_should_skip_path(path)) {
        return 0;
    }

    int saved_errno = errno;
    int fd = open(path, O_RDONLY | O_CLOEXEC);
    if (fd >= 0) {
        pmac_header_t hdr;
        if (probe_fd_header(fd, 0, (uint64_t)st->st_size, path, &hdr) == PMAC_STATUS_OK) {
            st->st_size = (off_t)hdr.plain_size;
        }
        close(fd);
    }
    errno = saved_errno;
    return 0;
}

static void *hook_mmap(void *addr, size_t length, int prot, int flags, int fd, off_t offset) {
    if (fd < 0 || length == 0 || offset < 0 ||
        (flags & MAP_ANONYMOUS) != 0 ||
        (prot & PROT_WRITE) != 0) {
        return mmap(addr, length, prot, flags, fd, offset);
    }

    pthread_once(&g_locks_once, init_fd_locks);
    pmac_fd_entry_t copy;
    int tracked = 0;

    int b = fd_bucket(fd);
    pthread_mutex_lock(&g_fd_locks[b]);
    pmac_fd_entry_t *e = fd_find_locked(fd);
    if (e) {
        copy = *e;
        tracked = 1;
    }
    pthread_mutex_unlock(&g_fd_locks[b]);

    if (!tracked) {
        return mmap(addr, length, prot, flags, fd, offset);
    }

    uint64_t logical_off;
    uint64_t phys_off;
    if (copy.is_asset_slice) {
        uint64_t uoff = (uint64_t)offset;
        if (uoff < copy.base_offset || uoff >= copy.base_offset + copy.hdr.plain_size) {
            return mmap(addr, length, prot, flags, fd, offset);
        }
        logical_off = uoff - copy.base_offset;
        phys_off = uoff;
    } else {
        logical_off = (uint64_t)offset;
        phys_off = copy.base_offset + logical_off;
    }

    int anon_flags = MAP_PRIVATE | MAP_ANONYMOUS | (flags & MAP_FIXED);
    void *mem = mmap(addr, length, PROT_READ | PROT_WRITE, anon_flags, -1, 0);
    if (mem == MAP_FAILED) {
        return MAP_FAILED;
    }

    if (logical_off < copy.hdr.plain_size) {
        uint64_t avail = copy.hdr.plain_size - logical_off;
        size_t to_read = ((uint64_t)length < avail) ? length : (size_t)avail;
        ssize_t n = pread_exact(fd, mem, to_read, (off_t)phys_off);
        if (n < 0 ||
            (n > 0 && pmac_decrypt_range(&copy.hdr, logical_off, (uint8_t *)mem, (size_t)n) != 0)) {
            int err = (n < 0) ? errno : EIO;
            munmap(mem, length);
            errno = err;
            return MAP_FAILED;
        }
    }

    if (prot != (PROT_READ | PROT_WRITE)) {
        (void)mprotect(mem, length, prot);
    }
    return mem;
}

static int hook_fcntl(int fd, int cmd, ...) {
    va_list ap;
    va_start(ap, cmd);
    int rc;
    switch (cmd) {
        case F_GETFD:
        case F_GETFL:
        case F_GETOWN:
            rc = fcntl(fd, cmd);
            break;
        case F_DUPFD:
#ifdef F_DUPFD_CLOEXEC
        case F_DUPFD_CLOEXEC:
#endif
        {
            int min_fd = va_arg(ap, int);
            rc = fcntl(fd, cmd, min_fd);
            if (rc >= 0) {
                fd_clone_entry(fd, rc);
            }
            break;
        }
        case F_SETFD:
        case F_SETFL:
        case F_SETOWN: {
            int arg = va_arg(ap, int);
            rc = fcntl(fd, cmd, arg);
            break;
        }
        default: {
            void *arg = va_arg(ap, void *);
            rc = fcntl(fd, cmd, arg);
            break;
        }
    }
    va_end(ap);
    return rc;
}

/* -------------------------------------------------------------------------- */
/* C stdio Hooks via Android Bionic `funopen`                                 */
/* Using `funopen` keeps fread/fseek/ftell/fgets/getc/ungetc/fgetpos/fclose   */
/* (and indirect function pointers in .rela.dyn) 100% handled by libc.        */
/* -------------------------------------------------------------------------- */

#ifdef __ANDROID__

typedef struct {
    int           fd;
    uint64_t      pos;
    pmac_header_t hdr;
} pmac_stdio_cookie_t;

static int pmac_cookie_read(void *cookie, char *buf, int len) {
    pmac_stdio_cookie_t *s = (pmac_stdio_cookie_t *)cookie;
    if (!s || !buf || len <= 0) {
        return 0;
    }
    if (s->pos >= s->hdr.plain_size) {
        return 0;
    }
    uint64_t avail = s->hdr.plain_size - s->pos;
    size_t to_read = ((uint64_t)len < avail) ? (size_t)len : (size_t)avail;
    ssize_t n;
    do {
        n = pread(s->fd, buf, to_read, (off_t)(PMAC_HEADER_SIZE + s->pos));
    } while (n < 0 && errno == EINTR);

    if (n <= 0) {
        return (int)n;
    }
    if (pmac_decrypt_range(&s->hdr, s->pos, (uint8_t *)buf, (size_t)n) != 0) {
        errno = EIO;
        return -1;
    }
    s->pos += (uint64_t)n;
    return (int)n;
}

static fpos_t pmac_cookie_seek(void *cookie, fpos_t offset, int whence) {
    pmac_stdio_cookie_t *s = (pmac_stdio_cookie_t *)cookie;
    if (!s) {
        errno = EINVAL;
        return (fpos_t)-1;
    }
    int64_t base;
    switch (whence) {
        case SEEK_SET: base = 0; break;
        case SEEK_CUR: base = (int64_t)s->pos; break;
        case SEEK_END: base = (int64_t)s->hdr.plain_size; break;
        default:
            errno = EINVAL;
            return (fpos_t)-1;
    }
    int64_t rel = (int64_t)offset;
    if (base < 0 ||
        (rel > 0 && base > INT64_MAX - rel) ||
        (rel < 0 && rel < -base)) {
        errno = EINVAL;
        return (fpos_t)-1;
    }
    int64_t target = base + rel;
    if (target < 0) {
        errno = EINVAL;
        return (fpos_t)-1;
    }
    s->pos = (uint64_t)target;
    return (fpos_t)target;
}

static int pmac_cookie_close(void *cookie) {
    pmac_stdio_cookie_t *s = (pmac_stdio_cookie_t *)cookie;
    if (!s) {
        return 0;
    }
    int rc = close(s->fd);
    pmac_secure_zero(s, sizeof(*s));
    free(s);
    return rc;
}

static FILE *hook_fopen(const char *path, const char *mode) {
    if (pmac_is_raw_bypass() || !is_readonly_fopen_mode(mode) || pmac_should_skip_path(path)) {
        return fopen(path, mode);
    }

    int fd = open(path, O_RDONLY | O_CLOEXEC);
    if (fd < 0) {
        return NULL;
    }

    struct stat st;
    if (fstat(fd, &st) != 0 || !S_ISREG(st.st_mode) || st.st_size < (off_t)PMAC_HEADER_SIZE) {
        FILE *fp = fdopen(fd, mode);
        if (!fp) {
            close(fd);
        }
        return fp;
    }

    pmac_header_t hdr;
    if (probe_fd_header(fd, 0, (uint64_t)st.st_size, path, &hdr) != PMAC_STATUS_OK) {
        FILE *fp = fdopen(fd, mode);
        if (!fp) {
            close(fd);
        }
        return fp;
    }

    pmac_stdio_cookie_t *cookie = (pmac_stdio_cookie_t *)calloc(1, sizeof(pmac_stdio_cookie_t));
    if (!cookie) {
        close(fd);
        errno = ENOMEM;
        return NULL;
    }
    cookie->fd = fd;
    cookie->pos = 0;
    cookie->hdr = hdr;

    FILE *fp = funopen(cookie, pmac_cookie_read, NULL, pmac_cookie_seek, pmac_cookie_close);
    if (!fp) {
        int err = errno;
        close(fd);
        pmac_secure_zero(cookie, sizeof(*cookie));
        free(cookie);
        errno = err;
        return NULL;
    }
    return fp;
}

static FILE *hook_freopen(const char *path, const char *mode, FILE *stream) {
    if (path && !pmac_is_raw_bypass() && is_readonly_fopen_mode(mode) &&
        !pmac_should_skip_path(path)) {
        int fd = open(path, O_RDONLY | O_CLOEXEC);
        if (fd >= 0) {
            struct stat st;
            pmac_header_t hdr;
            int is_pmac = (fstat(fd, &st) == 0 && S_ISREG(st.st_mode) &&
                           st.st_size >= (off_t)PMAC_HEADER_SIZE &&
                           probe_fd_header(fd, 0, (uint64_t)st.st_size, path, &hdr) == PMAC_STATUS_OK);
            close(fd);
            if (is_pmac) {
                if (stream) {
                    fclose(stream);
                }
                return hook_fopen(path, mode);
            }
        }
    }
    return freopen(path, mode, stream);
}

/* -------------------------------------------------------------------------- */
/* Android NDK AssetManager FD hook                                           */
/* -------------------------------------------------------------------------- */

static int hook_AAsset_openFileDescriptor(AAsset *asset, off_t *outStart, off_t *outLength) {
    int fd = AAsset_openFileDescriptor(asset, outStart, outLength);
    if (fd < 0) {
        return fd;
    }
    fd_untrack(fd);

    if (pmac_is_raw_bypass() || !outStart || !outLength || *outLength < (off_t)PMAC_HEADER_SIZE) {
        return fd;
    }

    pmac_header_t hdr;
    if (probe_fd_header(fd, *outStart, (uint64_t)(*outLength), "<apk_asset>", &hdr) == PMAC_STATUS_OK) {
        off_t cipher_start = *outStart + (off_t)PMAC_HEADER_SIZE;
        pmac_fd_entry_t entry;
        memset(&entry, 0, sizeof(entry));
        entry.active = 1;
        entry.is_asset_slice = 1;
        entry.base_offset = (uint64_t)cipher_start;
        entry.logical_pos = 0;
        entry.hdr = hdr;
        fd_track(fd, &entry);

        *outStart = cipher_start;
        *outLength = (off_t)hdr.plain_size;
    }
    return fd;
}

#endif /* __ANDROID__ */

/* -------------------------------------------------------------------------- */
/* Hook installer                                                             */
/* -------------------------------------------------------------------------- */

static pthread_mutex_t g_install_lock = PTHREAD_MUTEX_INITIALIZER;
static int g_hooked = 0;

int pmac_install_hooks(const char *target_lib) {
    const char *lib = (target_lib && target_lib[0]) ? target_lib : PMAC_TARGET_LIB;

    static const pmac_hook_entry_t k_hooks[] = {
        { "open",   (void *)hook_open,   NULL },
        { "close",  (void *)hook_close,  NULL },
        { "read",   (void *)hook_read,   NULL },
        { "lseek",  (void *)hook_lseek,  NULL },
        { "fstat",  (void *)hook_fstat,  NULL },
        { "stat",   (void *)hook_stat,   NULL },
        { "mmap",   (void *)hook_mmap,   NULL },
        { "fcntl",  (void *)hook_fcntl,  NULL },
#ifdef __ANDROID__
        { "fopen",                     (void *)hook_fopen,                     NULL },
        { "freopen",                   (void *)hook_freopen,                   NULL },
        { "AAsset_openFileDescriptor", (void *)hook_AAsset_openFileDescriptor, NULL },
#endif
    };

    pthread_once(&g_locks_once, init_fd_locks);
    pthread_mutex_lock(&g_install_lock);
    int slots = pmac_elf_hook_library(lib, k_hooks, sizeof(k_hooks) / sizeof(k_hooks[0]));
    if (slots > 0) {
        g_hooked = 1;
        PMAC_LOGI("Installed %d PLT/GOT hook slot(s) in %s (active key_id=%u%s)",
                  slots, lib, (unsigned)pmac_active_key_id(),
                  pmac_is_dev_sample_key() ? ", DEV_SAMPLE_KEY!" : "");
    } else if (slots == -1) {
        PMAC_LOGI("Target %s not mapped yet; call AssetCrypto.init() after System.loadLibrary.",
                  lib);
    } else {
        PMAC_LOGW("Hook attempt on %s returned %d", lib, slots);
    }
    pthread_mutex_unlock(&g_install_lock);
    return slots;
}

int pmac_is_hooked(void) {
    return __atomic_load_n(&g_hooked, __ATOMIC_ACQUIRE);
}
