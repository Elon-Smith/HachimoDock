"""Run the YDP430 on-screen Back key on a host.

Input: pet_p4_soft_back.h, the side-bar filter, the production touch decoders and
       the pet_p4_input_system_back() source.
Output: checks for the hit zone, the icon, tap recognition next to the side-bar
        filter, and the page-by-page Back behaviour without key bindings.
Position: pytest wrapper for the temporary touch Back key of the GY430/Pico430 boards.
Sync: update with pet_p4_soft_back.h, touch_task and pet_p4_input_system_back.
"""

import configparser
import os
from pathlib import Path
import subprocess

import pytest

ROOT = Path(__file__).resolve().parents[1]
INCLUDES = [
    "-I", str(ROOT / "main"),
    "-I", str(ROOT / "components/esp32_p4_wifi6_touch_lcd_4_3/include"),
]
# firmware/CMakeLists.txt derives this for every board that carries the panel.
PANEL = "-DPET_P4_PANEL_YDP430=1"


def build(tmp, name, program, flags=(), sources=()):
    source = tmp / f"{name}.c"
    source.write_text(program, encoding="utf-8")
    exe = tmp / (f"{name}.exe" if os.name == "nt" else name)
    subprocess.run(
        ["cc", "-std=c11", "-Wall", "-Werror", *INCLUDES, *flags, str(source),
         *[str(ROOT / "main" / f) for f in sources], "-o", str(exe)],
        check=True,
    )
    return exe


def test_key_geometry_and_icon_stay_inside_the_left_bar(tmp_path):
    exe = build(tmp_path, "geometry", r"""
#include "pet_p4_soft_back.h"
#include <assert.h>
#include <stdlib.h>
int main(void) {
    assert(PET_SOFT_BACK_ENABLED);
    /* The zone is at least a 48x48 target and never overlaps the canvas. */
    int width = 0, height = 0, ux, uy;
    for (int y = -2; y < YDP430_PANEL_HEIGHT + 2; ++y) {
        int row = 0;
        for (int x = -2; x < YDP430_PANEL_WIDTH + 2; ++x) {
            if (!pet_soft_back_hit(x, y)) continue;
            assert(x >= 0 && x < YDP430_PANEL_WIDTH && y >= 0 && y < YDP430_MARGIN);
            assert(!ydp430_touch_to_canvas(x, y, &ux, &uy));
            ++row;
        }
        if (row) { ++width; height = row; }
    }
    assert(width == YDP430_MARGIN && height == PET_SOFT_BACK_ZONE_HEIGHT && height >= 48);
    /* It sits at the landscape top: panel x = 479 is the top edge. */
    assert(pet_soft_back_hit(YDP430_PANEL_WIDTH - 1, 0) && !pet_soft_back_hit(0, 0));
    assert(!pet_soft_back_hit(YDP430_PANEL_WIDTH - 1, YDP430_PANEL_HEIGHT - 1));

    uint16_t *fb = calloc(YDP430_PANEL_WIDTH * YDP430_PANEL_HEIGHT, sizeof(*fb));
    assert(fb);
    pet_soft_back_draw(fb);
    int lit = 0, white = 0, tip_y = -1, tip_x_sum = 0, tip_n = 0;
    for (int y = 0; y < YDP430_PANEL_HEIGHT; ++y) for (int x = 0; x < YDP430_PANEL_WIDTH; ++x) {
        const uint16_t px = fb[y * YDP430_PANEL_WIDTH + x];
        if (!px) continue;
        assert(pet_soft_back_hit(x, y));
        ++lit;
        if (px != 0xFFFF) continue;
        ++white;
        /* Landscape x grows with panel y: the smallest y holds the arrow tip. */
        if (tip_y < 0) tip_y = y;
        if (y == tip_y) { tip_x_sum += x; ++tip_n; }
    }
    assert(lit > 2000 && white > 150);
    /* The tip is the single leftmost point, vertically centred in the icon. */
    const int icon_mid_x = PET_SOFT_BACK_ICON_X1 - 1 - PET_SOFT_BACK_ICON / 2;
    assert(tip_n == 1 && abs(tip_x_sum - icon_mid_x) <= 1);
    /* Both arms run to the right of the tip. */
    int right_of_tip = 0;
    for (int x = 0; x < YDP430_PANEL_WIDTH; ++x)
        right_of_tip += fb[(tip_y + 20) * YDP430_PANEL_WIDTH + x] == 0xFFFF;
    assert(right_of_tip >= 2);
    free(fb);
    return 0;
}
""", [PANEL, "-DPET_P4_SOFT_BACK=1"])
    subprocess.run([str(exe)], check=True)


def test_key_is_compiled_out_without_the_flag(tmp_path):
    exe = build(tmp_path, "disabled", r"""
#include "pet_p4_soft_back.h"
int main(void) { return PET_SOFT_BACK_ENABLED; }
""", [PANEL])
    subprocess.run([str(exe)], check=True)
    exe = build(tmp_path, "other_board", r"""
#include "pet_p4_soft_back.h"
int main(void) { return PET_SOFT_BACK_ENABLED; }
""", ["-DPET_P4_SOFT_BACK=1"])
    subprocess.run([str(exe)], check=True)


def test_taps_fire_once_and_never_leak_into_the_canvas(tmp_path):
    """Mirror one touch_task poll: stale handling, Back key, side-bar filter, decoders."""
    exe = build(tmp_path, "strokes", r"""
#include "pet_p4_soft_back.h"
#include "pet_p4_touch_core.h"
#include <assert.h>
#include <string.h>
typedef struct { int count, slot, x, y; } frame_t; /* count < 0: no fresh report */
typedef struct { int backs, downs, gestures, last_gesture; } outcome_t;
static pet_soft_back_t key;
static bool blocked;
static pet_p4_touch_decoder_t decoder;
static pet_p4_pointer_decoder_t pointer;
static int track = -1;
static uint64_t now = 1000, last_contact;
static outcome_t out;
static void poll(frame_t f) {
    now += 15;
    const bool fresh = f.count >= 0;
    bool pressed = fresh && f.count == 1, ambiguous = fresh && f.count > 1;
    int ux = decoder.current_x, uy = decoder.current_y;
    pet_p4_touch_event_t ev; pet_p4_pointer_event_t pe;
    if (!fresh) {
        ambiguous = pointer.down && now - last_contact >= 100;
        if (blocked && now - last_contact >= 100) blocked = false;
        if (now - last_contact >= 100) pet_soft_back_cancel(&key);
        if (!ambiguous) return;
    }
    if (fresh && pet_soft_back_update(&key, pressed, ambiguous, pointer.down, blocked,
                                      f.slot, f.x, f.y, now)) ++out.backs;
    if (fresh && !pressed && !ambiguous) blocked = false;
    if (pressed) {
        ambiguous = pointer.down && track != f.slot;
        track = f.slot; last_contact = now;
        if (!ydp430_touch_follow(&blocked, pointer.down, f.x, f.y, &ux, &uy)) {
            pressed = false; ambiguous = true;
        }
    }
    const bool has_pointer = pet_p4_pointer_update(&pointer, !ambiguous, pressed, ux, uy, now, &pe);
    if (has_pointer && pe.kind == PET_P4_POINTER_DOWN) ++out.downs;
    if (ambiguous || (has_pointer && pe.kind == PET_P4_POINTER_CANCEL)) {
        pet_p4_touch_decoder_init(&decoder, 48, 700);
        return;
    }
    if (pet_p4_touch_decoder_update(&decoder, pressed, ux, uy, now, &ev)) {
        ++out.gestures; out.last_gesture = (int) ev.gesture;
    }
}
static void hold(int count, int slot, int x, int y, int polls) {
    for (int i = 0; i < polls; ++i) poll((frame_t){count, slot, x, y});
}
static void release(void) { poll((frame_t){0, 0, 0, 0}); }
static void quiet(int polls) { for (int i = 0; i < polls; ++i) poll((frame_t){-1, 0, 0, 0}); }
static outcome_t take(void) { outcome_t o = out; memset(&out, 0, sizeof(out)); return o; }
enum { KX = 440, KY = 40, CX = 240, CY = 400 };
int main(void) {
    outcome_t o;
    pet_p4_touch_decoder_init(&decoder, 48, 700);
    assert(pet_soft_back_hit(KX, KY));

    /* A short tap is one Back and nothing for the canvas. */
    hold(1, 0, KX, KY, 5); release(); o = take();
    assert(o.backs == 1 && o.downs == 0 && o.gestures == 0);
    /* The next canvas tap is delivered normally. */
    hold(1, 0, CX, CY, 4); release(); o = take();
    assert(o.backs == 0 && o.downs == 1 && o.gestures == 1 && o.last_gesture == PET_P4_TOUCH_TAP);
    /* Repeated taps fire once each. */
    for (int i = 0; i < 3; ++i) { hold(1, 0, KX, KY, 3); release(); quiet(2); }
    o = take(); assert(o.backs == 3 && o.downs == 0 && o.gestures == 0);
    /* A duplicated release report cannot fire a second time. */
    hold(1, 0, KX, KY, 3); release(); release(); o = take(); assert(o.backs == 1);

    /* Resting on the key is not a tap. */
    hold(1, 0, KX, KY, 80); release(); o = take(); assert(o.backs == 0 && o.gestures == 0);
    /* Sliding off the key cancels it, even after sliding back. */
    hold(1, 0, KX, KY, 3); hold(1, 0, 300, KY, 3); hold(1, 0, KX, KY, 3); release();
    o = take(); assert(o.backs == 0 && o.downs == 0);
    /* A contact that began elsewhere on the bar never becomes Back. */
    hold(1, 0, 100, KY, 3); hold(1, 0, KX, KY, 3); release(); o = take(); assert(o.backs == 0);
    hold(1, 0, 240, 760, 3); release(); o = take(); assert(o.backs == 0 && o.downs == 0);
    /* A canvas stroke dragged onto the key stays a canvas stroke. */
    hold(1, 0, 400, 90, 2); hold(1, 0, 430, 60, 2); hold(1, 0, KX, KY, 2); release();
    o = take(); assert(o.backs == 0 && o.downs == 1);
    /* A second finger voids the tap until every finger lifts. */
    hold(1, 0, KX, KY, 3); hold(2, 0, KX, KY, 2); hold(1, 0, KX, KY, 2); release();
    o = take(); assert(o.backs == 0);
    hold(2, 0, KX, KY, 2); hold(1, 0, KX, KY, 2); release(); o = take(); assert(o.backs == 0);
    /* A different finger taking over the slot is not the same tap. */
    hold(1, 0, KX, KY, 3); hold(1, 1, KX, KY, 3); release(); o = take(); assert(o.backs == 0);
    /* A lost release is dropped, and a late release report fires nothing. */
    hold(1, 0, KX, KY, 3); quiet(10); release(); o = take(); assert(o.backs == 0);
    /* Even with the recognizer idle, a contact owned by a canvas stroke or by
       the side-bar filter cannot arm the key. */
    pet_soft_back_t k = {0};
    assert(!pet_soft_back_update(&k, true, false, true, false, 0, KX, KY, 10));
    assert(!pet_soft_back_update(&k, false, false, false, false, 0, 0, 0, 25));
    assert(!pet_soft_back_update(&k, true, false, false, true, 0, KX, KY, 40));
    assert(!pet_soft_back_update(&k, false, false, false, false, 0, 0, 0, 55));
    assert(!pet_soft_back_update(&k, true, false, false, false, 0, KX, KY, 70));
    assert(pet_soft_back_update(&k, false, false, false, false, 0, 0, 0, 85));
    /* After all of that both the key and the canvas still work. */
    hold(1, 0, KX, KY, 3); release(); hold(1, 0, CX, CY, 3); release(); o = take();
    assert(o.backs == 1 && o.downs == 1 && o.gestures == 1);
    return 0;
}
""", [PANEL, "-DPET_P4_SOFT_BACK=1"], ["pet_p4_touch_core.c"])
    subprocess.run([str(exe)], check=True)


INPUT_FAKES = r"""
#include "pet_p4_protocol.h"
#include <assert.h>
#include <stdio.h>
#include <string.h>
#define PET_P4_MINIAPP_ACTION_MAX 48
#define PET_ALARM_PAGE "app_alarms"
typedef enum { PET_P4_INPUT_CONTROL_SCREEN_BACK = 6 } pet_p4_input_control_t;
typedef enum { PET_P4_INPUT_GESTURE_SHORT_PRESS = 2 } pet_p4_input_gesture_t;
typedef struct { pet_p4_input_control_t control; pet_p4_input_gesture_t gesture; int delta;
                 unsigned long long ts_ms; } pet_p4_input_event_t;
typedef struct { char event[40]; char action[24]; char value[160]; } pet_p4_input_binding_t;
typedef enum { PET_SETTINGS_BACK = 1 } pet_settings_input_t;
static bool conversation, settings, approval_valid;
static int denies, allows, cues_denied, cues_expired, stops, settings_backs, focus, bindings_read;
static int events; static char last_action[48], last_event[40]; static bool last_local;
static void copy_text(char *out, size_t n, const char *s) { snprintf(out, n, "%s", s); }
static const pet_p4_input_binding_t *active_binding(const char *e) { (void) e; ++bindings_read; return NULL; }
static bool pet_p4_conversation_active(const pet_p4_runtime_state_t *s) { (void) s; return conversation; }
static bool pet_settings_active(const pet_p4_runtime_state_t *s) { (void) s; return settings; }
static void pet_settings_input(pet_p4_runtime_state_t *s, pet_settings_input_t i, unsigned long long t) {
  (void) s; (void) t; assert(i == PET_SETTINGS_BACK); ++settings_backs; }
static void pet_p4_media_stop_background(pet_p4_send_line_fn f, void *c) { (void) f; (void) c; ++stops; }
static void pet_p4_miniapp_catalog_focus_active(void) { ++focus; }
static int pet_p4_audio_play_event_cue(const char *family) {
  if (!strcmp(family, "permission_denied")) ++cues_denied; else ++cues_expired; return 0; }
bool pet_p4_state_decide_approval(pet_p4_runtime_state_t *s, unsigned long long now, char *id, size_t n) {
  (void) now; s->approval_active = false; if (approval_valid) snprintf(id, n, "req-7"); return approval_valid; }
static void send_approval_decision(pet_p4_send_line_fn f, void *c, const char *id, bool allow) {
  (void) f; (void) c; assert(!strcmp(id, "req-7")); if (allow) ++allows; else ++denies; }
static void send_input_event(pet_p4_runtime_state_t *s, pet_p4_send_line_fn f, void *c,
    const pet_p4_input_event_t *e, const char *name, const char *gesture,
    const pet_p4_input_binding_t *b, const char *override, bool local) {
  (void) s; (void) f; (void) c;
  assert(e->control == PET_P4_INPUT_CONTROL_SCREEN_BACK && e->ts_ms == 77);
  assert(!strcmp(gesture, "short_press") && !strcmp(b->event, name));
  ++events; last_local = local;
  snprintf(last_event, sizeof(last_event), "%s", name);
  snprintf(last_action, sizeof(last_action), "%s", override[0] ? override : b->action);
}
static bool apply_local_action(pet_p4_runtime_state_t *state, const pet_p4_input_binding_t *binding,
    unsigned long long ts_ms, char *action_override, size_t action_override_size) {
  (void) action_override; (void) action_override_size;
"""

INPUT_MAIN = r"""
static void go(pet_p4_runtime_state_t *s, const char *page) {
  snprintf(s->screen_page, sizeof(s->screen_page), "%s", page);
  pet_p4_input_system_back(s, NULL, NULL, 77);
}
int main(void) {
  static pet_p4_runtime_state_t s;
  pet_p4_input_system_back(NULL, NULL, NULL, 77);
  /* A full-screen app leaves to the component centre, then to the home page. */
  go(&s, "app");
  assert(!strcmp(s.screen_page, "components") && focus == 1 && events == 1 && last_local);
  assert(!strcmp(last_action, "page_back") && !strcmp(last_event, "screen.back"));
  pet_p4_input_system_back(&s, NULL, NULL, 77);
  assert(!strcmp(s.screen_page, "main") && events == 2 && last_local && s.last_update_ms == 77);
  /* Home keeps the page and only stops background music. */
  pet_p4_input_system_back(&s, NULL, NULL, 77);
  assert(!strcmp(s.screen_page, "main") && stops == 1 && events == 3 && !strcmp(last_action, "media_stop"));
  go(&s, "touch_test");
  assert(!strcmp(s.screen_page, "main") && events == 4 && last_local);
#if PET_P4_EVENTS
  go(&s, PET_ALARM_PAGE);
  assert(!strcmp(s.screen_page, "app") && events == 4);
#endif
#if PET_P4_SYSTEM_WIFI
  settings = true; go(&s, "app");
  assert(settings_backs == 1 && !strcmp(s.screen_page, "app") && events == 4);
  settings = false;
#endif
  /* Realtime chat is asked to exit by the desktop; the page does not move. */
  conversation = true; go(&s, "app");
  assert(!strcmp(s.screen_page, "app") && events == 5 && !last_local && !strcmp(last_action, "realtime_chat"));
  conversation = false;
  /* A pending approval is denied exactly once, wins over every page and can never be allowed. */
  approval_valid = true; s.approval_active = true; conversation = true; go(&s, "app");
  assert(denies == 1 && allows == 0 && cues_denied == 1 && events == 5 && !strcmp(s.screen_page, "app"));
  conversation = false;
  approval_valid = false; s.approval_active = true; go(&s, "components");
  assert(denies == 1 && allows == 0 && cues_expired == 1 && !strcmp(s.screen_page, "components"));
  /* The key never consults the persisted bindings, which the GY board never loads. */
  assert(bindings_read == 0 && stops == 1);
#if !PET_P4_SYSTEM_WIFI
  /* A board built without the settings page never routes Back into it. */
  settings = true; go(&s, "components");
  assert(settings_backs == 0 && !strcmp(s.screen_page, "main"));
#endif
  return 0;
}
"""


@pytest.mark.parametrize("flags", [
    [PANEL, "-DPET_P4_PICO430=1", "-DPET_P4_EVENTS=1"],
    [PANEL, "-DPET_P4_GY430=1", "-DPET_P4_EVENTS=1", "-DPET_P4_SYSTEM_WIFI=1"],
])
def test_back_follows_the_page_without_key_bindings(tmp_path, flags):
    """Run the production pet_p4_input_system_back and page_back transition with host fakes."""
    source = (ROOT / "main/pet_p4_input.c").read_text(encoding="utf-8")
    begin = source.index('  if (strcmp(binding->action, "page_back") == 0) {',
                         source.index("static bool apply_local_action("))
    page_back = source[begin:source.index('  if (strcmp(binding->action, "page_main") == 0) {', begin)]
    begin = source.index("void pet_p4_input_system_back(")
    system_back = source[begin:source.index("#define DEVICE_DOUBLE_PRESS_MS", begin)]
    system_back = system_back[:system_back.rindex("#endif")]
    assert "active_binding" not in system_back and "g_config" not in system_back
    program = INPUT_FAKES + page_back + "  return false;\n}\n" + system_back + INPUT_MAIN
    exe = build(tmp_path, "pages", program,
                [*flags, "-DPET_P4_SOFT_BACK=1", "-Wno-unused-function",
                 "-I", str(ROOT / "tests/vendor/cjson")])
    subprocess.run([str(exe)], check=True)


def test_key_is_wired_before_the_side_bar_filter_and_enabled_for_all_four_targets():
    touch = (ROOT / "main/pet_p4_touch.c").read_text(encoding="utf-8")
    task = touch[touch.index("static void touch_task(void *arg) {"):touch.index("static esp_err_t identify_register_touch")]
    update = task.index("pet_soft_back_update(&back_key, pressed, contact_ambiguous,")
    assert update < task.index("ydp430_touch_follow(&border_blocked, pointer.down, x, y, &ui_x, &ui_y)")
    assert task.index("pet_soft_back_cancel(&back_key);") < task.index("if (!contact_ambiguous) {")
    process = touch[touch.index("void pet_p4_touch_process("):]
    assert process.index("pet_p4_input_system_back(state, send_line, ctx, sample.back_ts_ms);") < process.index("bool test = state")
    lcd = (ROOT / "main/pet_p4_lcd.c").read_text(encoding="utf-8")
    clear = lcd.index("memset(scanout, 0, bytes);")
    assert clear < lcd.index("pet_soft_back_draw(scanout);", clear) < lcd.index("esp_cache_msync(scanout, bytes", clear)
    assert "extra_configs = boards/ydp430.ini" in (ROOT / "platformio.ini").read_text(encoding="utf-8")
    ini = configparser.ConfigParser(interpolation=None)
    ini.read(ROOT / "boards/ydp430.ini", encoding="utf-8")
    assert "-DPET_P4_SOFT_BACK=1" in ini["ydp430"]["build_flags"]
    for env in ("gy430_v1", "gy430_v3", "pico430_v1", "pico430_v3"):
        assert "${ydp430.build_flags}" in ini[f"env:esp32_p4_{env}"]["build_flags"]
