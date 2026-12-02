"""Exercise the Pico/YDP430 panel path and the destructive flash selection gate."""
from pathlib import Path
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from pico430_flash import select_image


def test_chip_and_capacity_selection():
    images = [(1, 199, b"legacy"), (300, 399, b"v3")]
    for rev in (1, 103, 199):
        assert select_image(images, rev, "32MB") == b"legacy"
    for rev in (300, 302, 399):
        assert select_image(images, rev, "32MB") == b"v3"
    for rev in (0, 200, 299, 400):
        with pytest.raises(ValueError):
            select_image(images, rev, "32MB")
    for size in (None, "8MB", "16MB", "64MB"):
        with pytest.raises(ValueError):
            select_image(images, 103, size)


def test_pico_panel_initialization(tmp_path):
    """Check actual DCS writes, DPI ordering, reset and failed-write propagation."""
    driver = (ROOT / "components/esp32_p4_wifi6_touch_lcd_4_3/st7102.c").read_text(encoding="utf-8")
    implementation = driver[driver.index("static const char *TAG"):]
    harness = r'''
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#define PET_P4_PANEL_YDP430 1
typedef int esp_err_t, esp_lcd_dpi_panel_config_t;
typedef void *esp_lcd_dsi_bus_handle_t, *esp_lcd_panel_io_handle_t;
typedef struct panel {
    void *user_data;
    esp_err_t (*init)(struct panel *), (*del)(struct panel *), (*reset)(struct panel *);
    esp_err_t (*disp_on_off)(struct panel *, bool);
} esp_lcd_panel_t, *esp_lcd_panel_handle_t;
enum { ESP_OK, ESP_ERR_NO_MEM, LCD_CMD_SWRESET=1, LCD_CMD_DISPON=0x29, LCD_CMD_DISPOFF=0x28 };
#define ESP_RETURN_ON_ERROR(call,tag,...) do { (void)(tag); int e=(call); if(e) return e; } while(0)
#define pdMS_TO_TICKS(ms) (ms)
static int waited, step, reset_seen, b0_seen, sleep_out, display_on, fail_cmd=-1;
static esp_lcd_panel_t dpi;
static void vTaskDelay(int ms) { waited += ms; }
static int dpi_init(esp_lcd_panel_t *p) { assert(p==&dpi && display_on); ++step; return 0; }
static int dpi_del(esp_lcd_panel_t *p) { assert(p==&dpi); return 0; }
static int esp_lcd_new_panel_dpi(void *b,const int *c,esp_lcd_panel_handle_t *out) {
    assert(b && c); dpi.init=dpi_init; dpi.del=dpi_del; *out=&dpi; return 0;
}
static int esp_lcd_panel_io_tx_param(void *io,int cmd,const void *data,size_t size) {
    assert(io==&dpi);
    if(cmd==fail_cmd) return -7;
    if(cmd==1) { assert(!size); reset_seen=1; }
    if(cmd==0xb0) {
        static const uint8_t ydp[]={0x22,0x57,0x1e,0x61,0x2f,0x57,0x61};
        assert(size==sizeof(ydp) && !memcmp(data,ydp,size)); b0_seen=1;
    }
    if(cmd==0x11) { assert(reset_seen && b0_seen); sleep_out=1; }
    if(cmd==0x29) { assert(sleep_out && waited>=240); display_on=1; }
    return 0;
}
'''
    harness += implementation + r'''
int main(void) {
    int config=0; esp_lcd_panel_handle_t panel=0;
    assert(bsp_new_st7102_panel(&config,&dpi,&config,&panel)==0);
    assert(panel->reset(panel)==0 && panel->init(panel)==0 && step==1);
    fail_cmd=0xb0;
    assert(panel->init(panel)==-7 && step==1);
    assert(panel->del(panel)==0);
}
'''
    source, exe = tmp_path / "panel.c", tmp_path / "panel.exe"
    source.write_text(harness, encoding="utf-8")
    subprocess.run(["cc", "-std=c11", "-Wall", "-Werror", "-I",
                    str(ROOT / "components/esp32_p4_wifi6_touch_lcd_4_3/priv_include"),
                    str(source), "-o", str(exe)], check=True)
    subprocess.run([str(exe)], check=True)


def test_pico_canvas_and_side_bar_strokes(tmp_path, monkeypatch):
    import gy430_port_test as shared
    compile_original = shared.compile_host
    def compile_pico(tmp, program, sources, flags=()):
        return compile_original(tmp, program, sources,
                                (*flags, "-UPET_P4_GY430", "-DPET_P4_PICO430=1"))
    monkeypatch.setattr(shared, "compile_host", compile_pico)
    shared.test_side_bar_strokes(tmp_path)


def test_pico_st7123_accepts_800_lines_and_rejects_wrong_panel(tmp_path):
    for name in ("esp_err.h", "driver/i2c_master.h", "freertos/task.h", "freertos/FreeRTOS.h"):
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text('#include "cst328_host_stubs.h"\n', encoding="utf-8")
    (tmp_path / "esp_log.h").write_text('#define ESP_LOGW(...) ((void)0)\n', encoding="utf-8")
    source = r'''
#include <assert.h>
#include <string.h>
#include "pet_p4_touch_st7123.h"
static uint8_t regs[128];
static int devices;
void vTaskDelay(unsigned ms) { assert(ms); ++regs[11]; }
esp_err_t i2c_master_bus_add_device(void *bus,const i2c_device_config_t *cfg,void **out) {
    assert(bus==regs && cfg->device_address==0x55 && cfg->scl_speed_hz==100000);
    *out=regs; ++devices; return ESP_OK;
}
esp_err_t i2c_master_bus_rm_device(void *dev) { assert(dev==regs); --devices; return ESP_OK; }
esp_err_t i2c_master_transmit_receive(void *dev,const uint8_t *a,size_t n,uint8_t *out,size_t len,int timeout) {
    assert(dev==regs && n==2 && !a[0] && timeout==50 && a[1]+len<=sizeof(regs));
    memcpy(out,regs+a[1],len); return ESP_OK;
}
int main(void) {
    pet_st7123_t touch={0}; pet_st7123_frame_t frame;
    regs[5]=1; regs[6]=224; regs[7]=2; regs[8]=128; regs[9]=1;
    assert(pet_st7123_open(regs,&touch)==ESP_ERR_NOT_SUPPORTED && !devices);
    regs[7]=3; regs[8]=32;
    assert(pet_st7123_open(regs,&touch)==ESP_OK && devices==1);
    regs[0x10]=8; regs[0x14]=0x81; regs[0x15]=223; regs[0x16]=3; regs[0x17]=31;
    assert(pet_st7123_read(&touch,&frame)==ESP_OK && frame.count==1 && frame.x==479 && frame.y==799);
    regs[0x17]=32;
    assert(pet_st7123_read(&touch,&frame)==ESP_ERR_INVALID_RESPONSE);
    assert(i2c_master_bus_rm_device(touch.device)==ESP_OK && !devices);
}
'''
    path, exe = tmp_path / "touch.c", tmp_path / "touch.exe"
    path.write_text(source, encoding="utf-8")
    subprocess.run(["cc", "-std=c11", "-Wall", "-Werror", "-DPET_P4_PICO430=1", "-DPET_P4_PANEL_YDP430=1",
                    "-I", str(tmp_path), "-I", str(ROOT / "main"), "-I", str(ROOT / "tests"),
                    "-I", str(ROOT / "components/esp32_p4_wifi6_touch_lcd_4_3/include"),
                    str(path), str(ROOT / "main/pet_p4_touch_st7123.c"), "-o", str(exe)], check=True)
    subprocess.run([str(exe)], check=True)

