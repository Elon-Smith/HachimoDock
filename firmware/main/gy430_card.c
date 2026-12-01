/* The adapter has no card-detect switch. Mount at boot, and switch back to
 * internal flash on a playback I/O error. Never format the user's card. */
#if PET_P4_GY430
#include "gy430_card.h"
#include "gy430_card_hashes.h"
#include "bsp/esp32_p4_wifi6_touch_lcd_4_3.h"
#include "driver/gpio.h"
#include "esp_heap_caps.h"
#include "esp_log.h"
#include "esp_timer.h"
#include "mbedtls/sha256.h"
#include <errno.h>
#include <dirent.h>
#include <fcntl.h>
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include <stdatomic.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

#ifndef O_BINARY
#define O_BINARY 0
#endif

#define DEFAULT_PACK GY_CARD_DIR "/DEFAULT.BIN"
#define CUSTOM_PACK GY_CUSTOM_DIR "/MEDIA.BIN"
#define CUSTOM_STAGE GY_CUSTOM_DIR "/MEDIA.TMP"
#define CUSTOM_SEAL GY_CUSTOM_DIR "/PACK.OK"
#define TAG "gy430-card"

/* Bulk card reads bypass stdio. With CONFIG_FATFS_VFS_FSTAT_BLKSIZE=0 a FILE
 * refills 128 bytes at a time, so FatFS issues one SDMMC command per 512-byte
 * sector. Reading whole sectors from a sector-aligned position into a buffer
 * that meets the P4 PSRAM cache-line rule (64 or 128 bytes) lets FatFS hand
 * them straight to multi-block DMA. */
#define CARD_SECTOR 512U
#define CARD_IO_ALIGN 128U
#define CARD_IO_WINDOW (32U * 1024U)

static atomic_bool mounted, full_default, custom_valid, recover;
static atomic_int mount_error;
static atomic_uint verify_ms, reads, read_failures, recoveries, read_us_max;
static atomic_ullong read_bytes, read_us_total;

static unsigned char *io_alloc(size_t bytes) {
    return heap_caps_aligned_alloc(CARD_IO_ALIGN, bytes, MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT);
}

static bool read_full(int fd, unsigned char *dst, size_t want, size_t *got) {
    size_t total = 0;
    while (total < want) {
        const long n = (long)read(fd, dst + total, want - total);
        if (n < 0) return false;
        if (n == 0) break;
        total += (size_t)n;
    }
    *got = total;
    return true;
}

/* Copy [offset, offset + size) through sector-aligned reads of at most window bytes. */
static bool read_span(int fd, size_t offset, unsigned char *out, size_t size,
                      unsigned char *io, size_t window) {
    while (size) {
        const size_t base = offset & ~(size_t)(CARD_SECTOR - 1U), skip = offset - base;
        size_t want = skip + size;
        want = want > window ? window : (want + CARD_SECTOR - 1U) & ~(size_t)(CARD_SECTOR - 1U);
        size_t got = 0;
        if (lseek(fd, (off_t)base, SEEK_SET) != (off_t)base || !read_full(fd, io, want, &got) ||
            got <= skip) return false;
        size_t take = got - skip;
        if (take > size) take = size;
        memcpy(out, io + skip, take);
        out += take;
        offset += take;
        size -= take;
        if (size && got < want) return false;
    }
    return true;
}

static void note_read(bool ok, size_t bytes, int64_t started_us) {
    const int64_t elapsed = esp_timer_get_time() - started_us;
    const unsigned us = elapsed <= 0 ? 0U : elapsed >= UINT32_MAX ? UINT32_MAX : (unsigned)elapsed;
    atomic_fetch_add(&reads, 1U);
    if (ok) atomic_fetch_add(&read_bytes, (unsigned long long)bytes);
    else atomic_fetch_add(&read_failures, 1U);
    atomic_fetch_add(&read_us_total, (unsigned long long)us);
    unsigned previous = atomic_load(&read_us_max);
    while (us > previous && !atomic_compare_exchange_weak(&read_us_max, &previous, us)) {
    }
}

static bool file_hash(const char *path, unsigned char digest[32], size_t limit) {
    const int fd = open(path, O_RDONLY | O_BINARY);
    if (fd < 0) return false;
    unsigned char fallback[1024];
    unsigned char *io = io_alloc(CARD_IO_WINDOW);
    unsigned char *buffer = io ? io : fallback;
    const size_t chunk = io ? CARD_IO_WINDOW : sizeof(fallback);
    mbedtls_sha256_context sha;
    mbedtls_sha256_init(&sha);
    bool ok = mbedtls_sha256_starts(&sha, 0) == 0;
    size_t total = 0, got = chunk;
    while (ok && got == chunk) {
        ok = read_full(fd, buffer, chunk, &got);
        total += got;
        ok = ok && total <= limit && (!got || mbedtls_sha256_update(&sha, buffer, got) == 0);
    }
    ok = ok && total && mbedtls_sha256_finish(&sha, digest) == 0;
    mbedtls_sha256_free(&sha);
    heap_caps_free(io);
    return close(fd) == 0 && ok;
}

static bool matches(const char *path, const unsigned char expected[32], size_t limit) {
    unsigned char actual[32];
    return file_hash(path, actual, limit) && memcmp(actual, expected, 32) == 0;
}

static bool make_dir(const char *path) {
    struct stat st;
    return mkdir(path, 0775) == 0 || (errno == EEXIST && stat(path, &st) == 0 && S_ISDIR(st.st_mode));
}

static bool owned_asset_name(const char *name) {
    return strncmp(name, "s1_", 3) == 0 && strspn(name + 3, "0123456789abcdef") == 16;
}

/* Include optional PCM and other finalized custom files. Walk lexical order so
 * copying a card through a reader cannot change a valid pack's identity. */
static bool custom_hashes(const char *manifest, unsigned char digests[64]) {
    unsigned char digest[32];
    if (!file_hash(manifest, digest, 64 * 1024) ||
        !file_hash(CUSTOM_PACK, digests, GY_CUSTOM_CAPACITY)) return false;
    mbedtls_sha256_context sha;
    mbedtls_sha256_init(&sha);
    bool ok = mbedtls_sha256_starts(&sha, 0) == 0 &&
              mbedtls_sha256_update(&sha, digest, sizeof(digest)) == 0;
    char previous[20] = {0};
    while (ok) {
        DIR *dir = opendir(GY_CUSTOM_DIR);
        if (!dir) { ok = false; break; }
        char next[20] = {0};
        struct dirent *entry;
        errno = 0;
        while ((entry = readdir(dir)) != NULL) {
            const char *name = entry->d_name;
            if (owned_asset_name(name) && !name[19] && strcmp(name, previous) > 0 &&
                (!next[0] || strcmp(name, next) < 0)) memcpy(next, name, sizeof(next));
        }
        ok = errno == 0;
        closedir(dir);
        if (!ok || !next[0]) break;
        char path[80];
        snprintf(path, sizeof(path), GY_CUSTOM_DIR "/%s", next);
        ok = file_hash(path, digest, GY_CUSTOM_CAPACITY) &&
             mbedtls_sha256_update(&sha, (const unsigned char *)next, 19) == 0 &&
             mbedtls_sha256_update(&sha, digest, sizeof(digest)) == 0;
        memcpy(previous, next, sizeof(previous));
    }
    ok = ok && mbedtls_sha256_finish(&sha, digests + 32) == 0;
    mbedtls_sha256_free(&sha);
    return ok;
}

void gy430_card_mount(void) {
    gpio_set_level(GPIO_NUM_45, 0); /* TF_VCC P-MOS on the GY schematic. */
    gpio_set_direction(GPIO_NUM_45, GPIO_MODE_OUTPUT);
    vTaskDelay(pdMS_TO_TICKS(20));
    const int err = bsp_sdcard_mount();
    atomic_store(&mount_error, err);
    if (err != ESP_OK || !make_dir(GY_CARD_DIR)) {
        /* WARN is the production log ceiling; this line is the bring-up record. */
        ESP_LOGW(TAG, "no usable TF card (error %d); using the seven built-in animations", err);
        return;
    }
    const int64_t started_us = esp_timer_get_time();
    atomic_store(&mounted, make_dir(GY_CUSTOM_DIR));
    bool full = matches(GY_CARD_DIR "/DEFAULT.ID", gy430_default_id, 66) &&
                matches(GY_CARD_DIR "/DEFAULT.JSN", gy430_default_jsn, 65536) &&
                matches(DEFAULT_PACK, gy430_default_bin, GY_CUSTOM_CAPACITY);
    atomic_store(&full_default, full);
    FILE *seal = fopen(CUSTOM_SEAL, "rb");
    if (seal) {
        unsigned char expected[64], actual[64];
        bool valid = fread(expected, 1, sizeof(expected), seal) == sizeof(expected) &&
                     fgetc(seal) == EOF && !ferror(seal);
        if (fclose(seal) != 0) valid = false;
        valid = valid && custom_hashes(GY_CUSTOM_DIR "/MANIFEST.JSN", actual) &&
                memcmp(expected, actual, sizeof(actual)) == 0;
        atomic_store(&custom_valid, valid);
    }
    const int64_t elapsed_ms = (esp_timer_get_time() - started_us) / 1000;
    atomic_store(&verify_ms, elapsed_ms <= 0 ? 0U : (unsigned)elapsed_ms);
    ESP_LOGW(TAG, "TF card: %s default animations, custom pack %s, verified in %u ms",
             full ? "16 card" : "7 built-in", atomic_load(&custom_valid) ? "verified" : "absent",
             atomic_load(&verify_ms));
}

void gy430_card_stats(gy430_card_stats_t *out) {
    if (!out) return;
    *out = (gy430_card_stats_t){
        .mounted = atomic_load(&mounted),
        .default16 = atomic_load(&full_default),
        .custom_verified = atomic_load(&custom_valid),
        .mount_error = atomic_load(&mount_error),
        .verify_ms = atomic_load(&verify_ms),
        .reads = atomic_load(&reads),
        .read_failures = atomic_load(&read_failures),
        .recoveries = atomic_load(&recoveries),
        .read_us_max = atomic_load(&read_us_max),
        .read_bytes = atomic_load(&read_bytes),
        .read_us_total = atomic_load(&read_us_total),
    };
}

bool gy430_card_present(void) { return atomic_load(&mounted); }
bool gy430_card_default(void) { return atomic_load(&full_default); }
bool gy430_card_custom_valid(void) { return atomic_load(&custom_valid); }
bool gy430_card_recover_requested(void) { return atomic_load(&recover); }
bool gy430_card_recover_pending(void) {
    if (!atomic_load(&recover)) return false;
    atomic_store(&full_default, false);
    atomic_store(&custom_valid, false);
    atomic_store(&mounted, false);
    atomic_store(&recover, false);
    atomic_fetch_add(&recoveries, 1U);
    return true;
}

static bool remove_owned(const char *path) {
    return unlink(path) == 0 || errno == ENOENT;
}

bool gy430_card_invalidate(void) {
    atomic_store(&custom_valid, false);
    return gy430_card_present() && remove_owned(CUSTOM_SEAL) && remove_owned(CUSTOM_STAGE);
}

bool gy430_card_clear_metadata(void) {
    if (!gy430_card_present()) return false;
    atomic_store(&custom_valid, false);
    if (!remove_owned(CUSTOM_SEAL) || !remove_owned(GY_CUSTOM_DIR "/MANIFEST.JSN") ||
        !remove_owned(GY_CUSTOM_DIR "/MANIFEST.TMP") || !remove_owned(GY_CUSTOM_DIR "/READY.ID")) return false;
    DIR *dir = opendir(GY_CUSTOM_DIR);
    if (!dir) return false;
    struct dirent *entry;
    bool ok = true;
    while (ok && (entry = readdir(dir)) != NULL) {
        const char *name = entry->d_name;
        if (!owned_asset_name(name) ||
            (name[19] && strcmp(name + 19, ".tmp"))) continue;
        char path[80];
        snprintf(path, sizeof(path), GY_CUSTOM_DIR "/%.23s", name);
        ok = remove_owned(path);
    }
    closedir(dir);
    return ok;
}

bool gy430_card_begin(void) {
    if (!gy430_card_invalidate()) return false;
    FILE *file = fopen(CUSTOM_STAGE, "wb");
    return file && fclose(file) == 0;
}

bool gy430_card_write(size_t offset, const void *data, size_t size) {
    if (offset > GY_CUSTOM_CAPACITY || size > GY_CUSTOM_CAPACITY - offset) return false;
    FILE *file = fopen(CUSTOM_STAGE, "r+b");
    if (!file) return false;
    bool ok = fseek(file, (long)offset, SEEK_SET) == 0 && fwrite(data, 1, size, file) == size;
    if (fclose(file) != 0) ok = false;
    if (ok && offset == 0) {
        ok = remove_owned(CUSTOM_PACK) && rename(CUSTOM_STAGE, CUSTOM_PACK) == 0;
    }
    return ok;
}

bool gy430_card_custom_seal(const char *manifest) {
    unsigned char digest[64];
    if (!gy430_card_present() || !custom_hashes(manifest, digest)) return false;
    FILE *file = fopen(CUSTOM_SEAL, "wb");
    if (!file) return false;
    bool ok = fwrite(digest, 1, sizeof(digest), file) == sizeof(digest);
    if (fclose(file) != 0) ok = false;
    atomic_store(&custom_valid, ok);
    return ok;
}

bool gy430_card_read(int slot, size_t offset, void *out, size_t size) {
    if (atomic_load(&recover)) return false;
    const int64_t started_us = esp_timer_get_time();
    /* Room for the request plus the partial sectors at both ends. */
    size_t window = (size + 2U * CARD_SECTOR - 1U) / CARD_SECTOR * CARD_SECTOR;
    if (window > CARD_IO_WINDOW) window = CARD_IO_WINDOW;
    unsigned char *io = io_alloc(window);
    const int fd = open(slot == 0 ? DEFAULT_PACK : CUSTOM_PACK, O_RDONLY | O_BINARY);
    bool ok = fd >= 0;
    if (ok && io) {
        ok = read_span(fd, offset, out, size, io, window);
    } else if (ok) {
        size_t got = 0;
        ok = lseek(fd, (off_t)offset, SEEK_SET) == (off_t)offset &&
             read_full(fd, out, size, &got) && got == size;
    }
    if (fd >= 0 && close(fd) != 0) ok = false;
    heap_caps_free(io);
    note_read(ok, size, started_us);
    if (!ok && (slot == 0 || gy430_card_custom_valid())) {
        /* Hold the old source (failing closed) until the main loop retires its
         * raw index and publishes the replacement manifest/revision together. */
        if (!atomic_exchange(&recover, true))
            ESP_LOGW(TAG, "TF card read failed in slot %d; falling back to internal animations", slot);
    }
    return ok;
}
#endif
