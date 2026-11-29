"""Run the GY geometry, animation selector and FAT file backend on a host."""

import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from build_factory_image import (
    GY_FAMILIES,
    build_default_appearance_tree,
    load_factory_config,
    slot_file_name,
)
from build_gy430_card import build


def write(root, name, text):
    target = root / name
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding="utf-8")


def compile_host(tmp, program, sources, flags=()):
    write(tmp, "test.c", program)
    exe = tmp / ("probe.exe" if os.name == "nt" else "probe")
    subprocess.run(
        [
            "cc",
            "-std=c11",
            "-DPET_P4_GY430=1",
            "-I",
            str(tmp),
            "-I",
            str(ROOT / "main"),
            "-I",
            str(ROOT / "components/esp32_p4_wifi6_touch_lcd_4_3/include"),
            str(tmp / "test.c"),
            *[str(ROOT / "main" / f) for f in sources],
            *flags,
            "-o",
            str(exe),
        ],
        check=True,
    )
    return exe


def test_all_panel_pixels_and_clip_selection(tmp_path):
    cfg = load_factory_config(ROOT, None)
    cfg["board"] = "gy430"
    fallback = build_default_appearance_tree(ROOT, tmp_path, cfg)
    full = build(tmp_path)
    manifest = slot_file_name(0, "p4/manifest.json")
    assert fallback["families"] == 7 and fallback["rawPayloadBytes"] == 3610133
    files = [fallback["tree"] / manifest, full / "DEFAULT.JSN"]
    write(
        tmp_path,
        "esp_heap_caps.h",
        """#include <stdlib.h>
#define MALLOC_CAP_SPIRAM 0
#define MALLOC_CAP_8BIT 0
#define heap_caps_calloc(n,s,caps) calloc(n,s)
#define heap_caps_malloc(n,caps) malloc(n)
#define heap_caps_free free
""",
    )
    exe = compile_host(
        tmp_path,
        r"""
#include "bsp/gy430_geometry.h"
#include "pet_p4_rgb565_rotate.h"
#include "pet_p4_behavior.h"
#include <assert.h>
#include <stdio.h>
#include <string.h>
static uint16_t canvas[640*480], rotated[640*480];
static pet_p4_asset_catalog_t catalog;
int main(int argc, char **argv) {
    for(int i=0;i<640*480;i++) canvas[i]=(uint16_t)(i^(i>>13));
    assert(pet_rgb565_rotate_panel(rotated,640*480,canvas,640,480));
    for(int y=0;y<800;y++) for(int x=0;x<480;x++) {
        int u=-1,v=-1;
        bool inside=gy430_touch_to_canvas(x,y,&u,&v);
        assert(inside==(y>=80 && y<720));
        if(inside) assert(u==y-80 && v==479-x && rotated[(y-80)*480+x]==canvas[v*640+u]);
    }
    char manifest[65536]={0}; FILE *f=fopen(argv[1],"rb"); assert(f);
    assert(fread(manifest,1,sizeof(manifest)-1,f)>0); fclose(f);
    assert(pet_p4_asset_catalog_parse(&catalog,manifest));
    pet_p4_behavior_t b; pet_p4_behavior_init(&b);
    int ix=pet_p4_behavior_select(&b,&catalog,argv[2],1,15000);
    assert(ix>=0 && !strcmp(catalog.entries[ix].family,argv[3]));
    return 0;
}
""",
        ["pet_p4_assets.c", "pet_p4_behavior.c"],
    )
    for f in json.loads(files[1].read_bytes())["families"]:
        key = f["family"]
        expected = (
            key
            if key in GY_FAMILIES
            else {
                "working": "working.thinking",
                "touch": "touch.lick",
                "idle": "idle.wandering",
            }[key.split(".")[0]]
        )
        for path, result in zip(files, (expected, key)):
            subprocess.run([exe, path, key, result], check=True)


@pytest.fixture
def card_test(tmp_path):
    for include in (
        "driver/gpio.h",
        "esp_log.h",
        "freertos/FreeRTOS.h",
        "freertos/task.h",
    ):
        write(tmp_path, include, "")
    write(
        tmp_path,
        "bsp/esp32_p4_wifi6_touch_lcd_4_3.h",
        r"""
#include <stdlib.h>
#include <sys/stat.h>
#ifdef _WIN32
#include <direct.h>
#define mkdir(path, mode) _mkdir(path)
#endif
#define GPIO_NUM_45 45
#define GPIO_MODE_OUTPUT 1
#define ESP_OK 0
#define gpio_set_level(...) ((void)0)
#define gpio_set_direction(...) ((void)0)
#define vTaskDelay(...) ((void)0)
#define ESP_LOGI(...) ((void)0)
static inline int bsp_sdcard_mount(void) { return getenv("NO_CARD") ? -1 : 0; }
""",
    )
    write(
        tmp_path,
        "mbedtls/sha256.h",
        r"""
#ifdef _WIN32
#include <windows.h>
#include <bcrypt.h>
typedef struct {BCRYPT_ALG_HANDLE alg; BCRYPT_HASH_HANDLE obj;} mbedtls_sha256_context;
#define mbedtls_sha256_init(s) memset(s,0,sizeof(*(s)))
static int mbedtls_sha256_starts(mbedtls_sha256_context *s,int mode) {
    return BCryptOpenAlgorithmProvider(&s->alg,BCRYPT_SHA256_ALGORITHM,NULL,0) ||
           BCryptCreateHash(s->alg,&s->obj,NULL,0,NULL,0,0);
}
#define mbedtls_sha256_update(s,p,n) BCryptHashData((s)->obj,(PUCHAR)p,(ULONG)n,0)
#define mbedtls_sha256_finish(s,p) BCryptFinishHash((s)->obj,p,32,0)
#define mbedtls_sha256_free(s) do { BCryptDestroyHash((s)->obj); BCryptCloseAlgorithmProvider((s)->alg,0); } while(0)
#else
#include <openssl/sha.h>
typedef SHA256_CTX mbedtls_sha256_context;
#define mbedtls_sha256_init(s) ((void)0)
#define mbedtls_sha256_starts(s,mode) (!SHA256_Init(s))
#define mbedtls_sha256_update(s,p,n) (!SHA256_Update(s,p,n))
#define mbedtls_sha256_finish(s,p) (!SHA256_Final(p,s))
#define mbedtls_sha256_free(s) ((void)0)
#endif
""",
    )
    exe = compile_host(
        tmp_path,
        r"""
#include "gy430_card.h"
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
int main(int argc,char **argv) {
    gy430_card_mount();
    assert(gy430_card_default()==atoi(argv[1]));
    assert(gy430_card_custom_valid()==atoi(argv[2]));
    if(argc<4) return 0;
    if(!strcmp(argv[3],"missing")) { assert(!gy430_card_begin()); return 0; }
    if(!strcmp(argv[3],"unplug")) {
        assert(remove(GY_CARD_DIR "/DEFAULT.BIN")==0);
        char ch;
        assert(!gy430_card_read(0,0,&ch,1));
        assert(gy430_card_recover_pending() && !gy430_card_default());
        return 0;
    }
    assert(gy430_card_clear_metadata() && gy430_card_begin());
    assert(gy430_card_write(4096,"video",5));
    if(!strcmp(argv[3],"interrupted")) return 0;
    assert(gy430_card_write(0,"header",6));
    FILE *f=fopen(GY_CUSTOM_DIR "/MANIFEST.JSN","wb");assert(f);
    fputs("manifest",f);assert(fclose(f)==0);
    f=fopen(GY_CUSTOM_DIR "/s1_0123456789abcdef","wb");assert(f);
    fputs("sound",f);assert(fclose(f)==0);
    assert(gy430_card_custom_seal(GY_CUSTOM_DIR "/MANIFEST.JSN"));
    return 0;
}
""",
        ["gy430_card.c"],
        ['-DGY_CARD_DIR="HACHI430"', "-lbcrypt" if os.name == "nt" else "-lcrypto"],
    )
    return lambda *args, **kw: subprocess.run(
        [exe, *args], check=True, cwd=tmp_path, **kw
    )


def test_card_integrity_and_interrupted_writes(tmp_path, card_test):
    root = build(tmp_path)
    keep = root / "user-photo.jpg"
    keep.write_bytes(b"user file")
    card_test("0", "0", "missing", env={**os.environ, "NO_CARD": "1"})
    card_test("1", "0", "interrupted")
    card_test("1", "0", "commit")
    card_test("1", "1")
    (root / "CUSTOM/s1_0123456789abcdef").unlink()
    card_test("1", "0", "commit")
    raw = root / "CUSTOM/MEDIA.BIN"
    with raw.open("r+b") as f:
        f.seek(4096)
        f.write(b"X")
    card_test("1", "0", "commit")
    (root / "CUSTOM/MANIFEST.JSN").write_bytes(b"bad")
    card_test("1", "0", "interrupted")
    for name in ("DEFAULT.ID", "DEFAULT.JSN", "DEFAULT.BIN"):
        file = root / name
        original = file.read_bytes()
        file.write_bytes(original[: len(original) // 2])
        card_test("0", "0")
        file.write_bytes(original)
    card_test("1", "0", "unplug")
    assert keep.read_bytes() == b"user file"


def test_flasher_revision_and_flash_size_gate():
    from gy430_flash import select_image

    variants = [(1, 199, b"legacy"), (300, 399, b"v3")]
    for revision in (1, 100, 199):
        assert select_image(variants, revision, "16MB") == b"legacy"
    for revision in (300, 302, 399):
        assert select_image(variants, revision, "16MB") == b"v3"
    for revision in (0, 200, 299, 400):
        with pytest.raises(ValueError):
            select_image(variants, revision, "16MB")
    for size in ("8MB", "32MB", None):
        with pytest.raises(ValueError):
            select_image(variants, 100, size)
