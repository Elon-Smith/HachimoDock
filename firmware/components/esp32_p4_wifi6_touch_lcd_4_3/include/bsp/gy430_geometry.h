#pragma once
#include <stdbool.h>

enum { GY430_PANEL_WIDTH = 480, GY430_PANEL_HEIGHT = 800,
       GY430_CANVAS_WIDTH = 640, GY430_MARGIN = (GY430_PANEL_HEIGHT - GY430_CANVAS_WIDTH) / 2 };

static inline bool gy430_touch_to_canvas(int x, int y, int *ui_x, int *ui_y) {
    if (x < 0 || x >= GY430_PANEL_WIDTH || y < GY430_MARGIN ||
        y >= GY430_MARGIN + GY430_CANVAS_WIDTH) return false;
    *ui_x = y - GY430_MARGIN;
    *ui_y = GY430_PANEL_WIDTH - 1 - x;
    return true;
}

/* A contact that lands in a side bar is ignored until it is released. A stroke
 * that started on the canvas keeps tracking at the nearest canvas edge when it
 * crosses into a bar, so an overshooting swipe still completes. The caller
 * clears *blocked on release, including a release inferred from a timeout. */
static inline bool gy430_touch_follow(bool *blocked, bool stroke_active, int x, int y,
                                      int *ui_x, int *ui_y) {
    const bool inside = gy430_touch_to_canvas(x, y, ui_x, ui_y);
    if (!stroke_active && !inside) *blocked = true;
    if (*blocked) return false;
    if (!inside) {
        x = x < 0 ? 0 : x >= GY430_PANEL_WIDTH ? GY430_PANEL_WIDTH - 1 : x;
        y = y < GY430_MARGIN ? GY430_MARGIN
          : y >= GY430_MARGIN + GY430_CANVAS_WIDTH ? GY430_MARGIN + GY430_CANVAS_WIDTH - 1 : y;
        (void)gy430_touch_to_canvas(x, y, ui_x, ui_y);
    }
    return true;
}
