/* The adapter has no card-detect switch. Mount at boot, and switch back to
 * internal flash on a playback I/O error. Never format the user's card. */
#if PET_P4_GY430
#include "gy430_card.h"
#include "gy430_card_hashes.h"
#include "bsp/esp32_p4_wifi6_touch_lcd_4_3.h"
#include "driver/gpio.h"
#include "esp_log.h"
#include "mbedtls/sha256.h"
#include <errno.h>
#include <dirent.h>
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include <stdatomic.h>
#include <stdio.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

#define CUSTOM_PACK GY_CUSTOM_DIR "/MEDIA.BIN"
#define CUSTOM_STAGE GY_CUSTOM_DIR "/MEDIA.TMP"
#define CUSTOM_SEAL GY_CUSTOM_DIR "/PACK.OK"
#define TAG "gy430-card"
static atomic_bool mounted, full_default, custom_valid, recover;

static bool file_hash(const char *path, unsigned char digest[32], size_t limit) {
    FILE *file = fopen(path, "rb");
    if (!file) return false;
    unsigned char buffer[1024];
    mbedtls_sha256_context sha;
    mbedtls_sha256_init(&sha);
    bool ok = mbedtls_sha256_starts(&sha, 0) == 0;
    size_t total = 0, n;
    while (ok && (n = fread(buffer, 1, sizeof(buffer), file)) > 0) {
        total += n;
        ok = total <= limit && mbedtls_sha256_update(&sha, buffer, n) == 0;
    }
    ok = ok && total && !ferror(file) && mbedtls_sha256_finish(&sha, digest) == 0;
    mbedtls_sha256_free(&sha);
    return fclose(file) == 0 && ok;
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
    if (bsp_sdcard_mount() != ESP_OK || !make_dir(GY_CARD_DIR)) {
        ESP_LOGI(TAG, "using built-in seven animations");
        return;
    }
    atomic_store(&mounted, make_dir(GY_CUSTOM_DIR));
    bool full = matches(GY_CARD_DIR "/DEFAULT.ID", gy430_default_id, 66) &&
                matches(GY_CARD_DIR "/DEFAULT.JSN", gy430_default_jsn, 65536) &&
                matches(GY_CARD_DIR "/DEFAULT.BIN", gy430_default_bin, GY_CUSTOM_CAPACITY);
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
    ESP_LOGI(TAG, "using %s default animations, custom pack %s",
             full ? "16 card" : "7 built-in", atomic_load(&custom_valid) ? "verified" : "absent");
}

bool gy430_card_present(void) { return atomic_load(&mounted); }
bool gy430_card_default(void) { return atomic_load(&full_default); }
bool gy430_card_custom_valid(void) { return atomic_load(&custom_valid); }
bool gy430_card_recover_pending(void) {
    if (!atomic_load(&recover)) return false;
    atomic_store(&full_default, false);
    atomic_store(&custom_valid, false);
    atomic_store(&mounted, false);
    atomic_store(&recover, false);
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
    FILE *file = fopen(slot == 0 ? GY_CARD_DIR "/DEFAULT.BIN" : CUSTOM_PACK, "rb");
    bool ok = file && fseek(file, (long)offset, SEEK_SET) == 0 && fread(out, 1, size, file) == size;
    if (file && fclose(file) != 0) ok = false;
    if (!ok && (slot == 0 || gy430_card_custom_valid())) {
        /* Hold the old source (failing closed) until the main loop retires its
         * raw index and publishes the replacement manifest/revision together. */
        atomic_store(&recover, true);
    }
    return ok;
}
#endif
