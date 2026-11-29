#pragma once
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#ifndef GY_CARD_DIR
#define GY_CARD_DIR "/sdcard/HACHI430"
#endif
#define GY_CUSTOM_DIR GY_CARD_DIR "/CUSTOM"
#define GY_CUSTOM_CAPACITY 0x880000U

void gy430_card_mount(void);
bool gy430_card_present(void);
bool gy430_card_default(void);
bool gy430_card_recover_pending(void);
bool gy430_card_custom_valid(void);
bool gy430_card_custom_seal(const char *manifest);
bool gy430_card_clear_metadata(void);
bool gy430_card_begin(void);
bool gy430_card_invalidate(void);
bool gy430_card_write(size_t offset, const void *data, size_t size);
bool gy430_card_read(int slot, size_t offset, void *out, size_t size);
