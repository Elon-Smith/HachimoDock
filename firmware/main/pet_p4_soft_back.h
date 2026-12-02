/*
 * [Input] Raw YDP430 touch reports in panel coordinates and the panel scanout buffer.
 * [Output] One on-screen Back key in the left side bar: its hit zone, its icon and a
 *          tap recognizer that fires once per short tap.
 * [Pos] Temporary system navigation for YDP430 boards without the key daughterboard.
 *       Enabled by PET_P4_SOFT_BACK; remove the flag once physical keys are fitted.
 * [Sync] If this file changes, update `firmware/.folder.md` and `docs/hardware/SOFT_BACK.md`.
 */

#pragma once

#include <stdbool.h>
#include <stdint.h>

#include "bsp/gy430_geometry.h"

#if (PET_P4_GY430 || PET_P4_PICO430) && PET_P4_SOFT_BACK
#define PET_SOFT_BACK_ENABLED 1
#else
#define PET_SOFT_BACK_ENABLED 0
#endif

/* The panel is 480x800 portrait and is viewed in landscape: landscape x runs
 * along panel y, and the landscape top edge is panel x = 479. The 640x480
 * canvas covers panel y 80..719, so panel y 0..79 is the left side bar. */
enum {
  PET_SOFT_BACK_ZONE_HEIGHT = 120, /* landscape pixels from the top of the bar */
  PET_SOFT_BACK_ZONE_X0 = GY430_PANEL_WIDTH - PET_SOFT_BACK_ZONE_HEIGHT,
  PET_SOFT_BACK_ICON = 56,
  PET_SOFT_BACK_ICON_TOP = 16, /* landscape gap above the icon */
  PET_SOFT_BACK_ICON_Y0 = (GY430_MARGIN - PET_SOFT_BACK_ICON) / 2,
  PET_SOFT_BACK_ICON_X1 = GY430_PANEL_WIDTH - PET_SOFT_BACK_ICON_TOP, /* exclusive */
  PET_SOFT_BACK_MAX_TAP_MS = 1000,
  PET_SOFT_BACK_MAX_AGE_MS = 500,
};

static inline bool pet_soft_back_hit(int x, int y) {
  return x >= PET_SOFT_BACK_ZONE_X0 && x < GY430_PANEL_WIDTH && y >= 0 && y < GY430_MARGIN;
}

typedef enum { PET_SOFT_BACK_IDLE, PET_SOFT_BACK_ARMED, PET_SOFT_BACK_SPENT } pet_soft_back_phase_t;

typedef struct {
  pet_soft_back_phase_t phase;
  int slot;
  uint64_t down_ms;
} pet_soft_back_t;

/* A lost contact or a failed poll is never a tap. */
static inline void pet_soft_back_cancel(pet_soft_back_t *key) {
  key->phase = PET_SOFT_BACK_IDLE;
}

/* Feed every fresh controller report before the side-bar filter runs.
 * `contact` is exactly one finger, `multi` is more than one, and neither means
 * an explicit release. `stroke_active` says a canvas stroke owns the contact
 * and `bar_blocked` says the contact already began elsewhere on a side bar.
 * Returns true exactly once: when a contact that began on the key is released
 * on the key within the tap time, without a second finger or a slot change. */
static inline bool pet_soft_back_update(pet_soft_back_t *key, bool contact, bool multi,
                                        bool stroke_active, bool bar_blocked,
                                        int slot, int x, int y, uint64_t now_ms) {
  if (multi) {
    key->phase = PET_SOFT_BACK_SPENT;
    return false;
  }
  if (!contact) {
    const bool tap = key->phase == PET_SOFT_BACK_ARMED &&
      now_ms - key->down_ms <= PET_SOFT_BACK_MAX_TAP_MS;
    key->phase = PET_SOFT_BACK_IDLE;
    return tap;
  }
  if (key->phase == PET_SOFT_BACK_IDLE) {
    if (!stroke_active && !bar_blocked && pet_soft_back_hit(x, y)) {
      key->phase = PET_SOFT_BACK_ARMED;
      key->slot = slot;
      key->down_ms = now_ms;
    } else {
      key->phase = PET_SOFT_BACK_SPENT;
    }
  } else if (key->phase == PET_SOFT_BACK_ARMED &&
             (slot != key->slot || !pet_soft_back_hit(x, y) ||
              now_ms - key->down_ms > PET_SOFT_BACK_MAX_TAP_MS)) {
    key->phase = PET_SOFT_BACK_SPENT;
  }
  return false;
}

/* Icon pixel in key-local landscape coordinates (u right, v down, 0..55):
 * 0 leaves the bar black, otherwise an RGB565 colour. A rounded dark tile
 * carries a white left-pointing chevron. */
static inline uint16_t pet_soft_back_icon_px(int u, int v) {
  enum { N = PET_SOFT_BACK_ICON, R = 12, TILE = 0x39E7, STROKE = 0xFFFF };
  if (u < 0 || v < 0 || u >= N || v >= N) return 0;
  const int cu = u < R ? R : u >= N - R ? N - R - 1 : u;
  const int cv = v < R ? R : v >= N - R ? N - R - 1 : v;
  if ((u - cu) * (u - cu) + (v - cv) * (v - cv) > R * R) return 0;
  const int dv = v < N / 2 ? N / 2 - v : v - N / 2;
  const int du = u - (18 + dv);
  if (dv <= 16 && du >= -3 && du <= 3) return STROKE;
  return TILE;
}

/* Paint the icon into a 480x800 RGB565 scanout buffer. Only rows inside the
 * left side bar are touched, so canvas frames never overwrite it. */
static inline void pet_soft_back_draw(uint16_t *scanout) {
  for (int v = 0; v < PET_SOFT_BACK_ICON; ++v) {
    for (int u = 0; u < PET_SOFT_BACK_ICON; ++u) {
      const int x = PET_SOFT_BACK_ICON_X1 - 1 - v;
      const int y = PET_SOFT_BACK_ICON_Y0 + u;
      scanout[y * GY430_PANEL_WIDTH + x] = pet_soft_back_icon_px(u, v);
    }
  }
}
