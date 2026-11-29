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
