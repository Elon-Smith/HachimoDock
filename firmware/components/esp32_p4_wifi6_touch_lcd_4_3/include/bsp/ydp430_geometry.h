#pragma once
#include <stdbool.h>

enum { YDP430_PANEL_WIDTH = 480, YDP430_PANEL_HEIGHT = 800,
       YDP430_CANVAS_WIDTH = 640, YDP430_MARGIN = (YDP430_PANEL_HEIGHT - YDP430_CANVAS_WIDTH) / 2 };

static inline bool ydp430_touch_to_canvas(int x, int y, int *ui_x, int *ui_y) {
    if (x < 0 || x >= YDP430_PANEL_WIDTH || y < YDP430_MARGIN ||
        y >= YDP430_MARGIN + YDP430_CANVAS_WIDTH) return false;
    *ui_x = y - YDP430_MARGIN;
    *ui_y = YDP430_PANEL_WIDTH - 1 - x;
    return true;
}

/* A contact that lands in a side bar is ignored until it is released. A stroke
 * that started on the canvas keeps tracking at the nearest canvas edge when it
 * crosses into a bar, so an overshooting swipe still completes. The caller
 * clears *blocked on release, including a release inferred from a timeout. */
static inline bool ydp430_touch_follow(bool *blocked, bool stroke_active, int x, int y,
                                      int *ui_x, int *ui_y) {
    const bool inside = ydp430_touch_to_canvas(x, y, ui_x, ui_y);
    if (!stroke_active && !inside) *blocked = true;
    if (*blocked) return false;
    if (!inside) {
        x = x < 0 ? 0 : x >= YDP430_PANEL_WIDTH ? YDP430_PANEL_WIDTH - 1 : x;
        y = y < YDP430_MARGIN ? YDP430_MARGIN
          : y >= YDP430_MARGIN + YDP430_CANVAS_WIDTH ? YDP430_MARGIN + YDP430_CANVAS_WIDTH - 1 : y;
        (void)ydp430_touch_to_canvas(x, y, ui_x, ui_y);
    }
    return true;
}
