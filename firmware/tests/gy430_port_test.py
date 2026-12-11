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
            "-DPET_P4_PANEL_YDP430=1",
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
    assert fallback["families"] == 7 and fallback["rawPayloadBytes"] == 3272818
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
#include "bsp/ydp430_geometry.h"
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
        bool inside=ydp430_touch_to_canvas(x,y,&u,&v);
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


def write_card_mocks(root):
    """SDK stand-ins for gy430_card.c and the GY raw asset backend on a host."""
    for include in ("driver/gpio.h", "freertos/task.h"):
        write(root, include, "")
    write(root, "esp_log.h", "#define ESP_LOGI(...) ((void)0)\n#define ESP_LOGW(...) ((void)0)\n")
    write(root, "esp_timer.h", "static inline long long esp_timer_get_time(void) { return 0; }\n")
    # NO_IO_BUFFER exercises the unbuffered fallback taken when PSRAM is exhausted.
    write(
        root,
        "esp_heap_caps.h",
        r"""
#pragma once
#include <stdlib.h>
#define MALLOC_CAP_SPIRAM 0
#define MALLOC_CAP_8BIT 0
static inline void *heap_caps_aligned_alloc(size_t alignment, size_t size, unsigned caps) {
    (void)alignment; (void)caps;
    return getenv("NO_IO_BUFFER") ? NULL : malloc(size);
}
#define heap_caps_free free
""",
    )
    write(
        root,
        "freertos/FreeRTOS.h",
        r"""
#pragma once
typedef int portMUX_TYPE;
#define portMUX_INITIALIZER_UNLOCKED 0
#define portENTER_CRITICAL(m) ((void)(m))
#define portEXIT_CRITICAL(m) ((void)(m))
""",
    )
    write(
        root,
        "esp_partition.h",
        r"""
#pragma once
#include <stddef.h>
#include <stdint.h>
#define ESP_OK 0
#define ESP_FAIL -1
#define ESP_ERR_NOT_FOUND 0x105
#define ESP_PARTITION_TYPE_DATA 1
typedef int esp_err_t;
typedef struct { uint32_t address, size; } esp_partition_t;
static inline const esp_partition_t *esp_partition_find_first(int type, int subtype, const char *label) {
    (void)type; (void)subtype; (void)label; return NULL;
}
static inline esp_err_t esp_partition_read(const esp_partition_t *p, size_t offset, void *out, size_t size) {
    (void)p; (void)offset; (void)out; (void)size; return ESP_FAIL;
}
""",
    )
    write(
        root,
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
static inline int bsp_sdcard_mount(void) { return getenv("NO_CARD") ? -1 : 0; }
""",
    )
    write(
        root,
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


CARD_LIBS = ["-lbcrypt" if os.name == "nt" else "-lcrypto"]


@pytest.fixture
def card_test(tmp_path):
    write_card_mocks(tmp_path)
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
    if(!strcmp(argv[3],"read")) {
        /* Compare the sector-aligned reader with plain stdio at sector, window
         * and end-of-file edges, then prove an overrun fails closed. */
        FILE *ref=fopen(GY_CARD_DIR "/DEFAULT.BIN","rb");assert(ref);
        assert(fseek(ref,0,SEEK_END)==0);
        const size_t length=(size_t)ftell(ref);
        static const size_t offsets[]={0,1,511,512,513,4095,4099,32767,32768,32769,65535,1000003};
        static const size_t sizes[]={1,511,512,513,16384,32767,32768,32769,70001};
        unsigned char *want=malloc(80000),*got=malloc(80000);assert(want&&got);
        unsigned checked=0;
        for(size_t i=0;i<sizeof(offsets)/sizeof(*offsets);++i)
            for(size_t j=0;j<sizeof(sizes)/sizeof(*sizes);++j) {
                const size_t o=offsets[i],n=sizes[j];
                if(o+n>length) continue;
                assert(fseek(ref,(long)o,SEEK_SET)==0&&fread(want,1,n,ref)==n);
                memset(got,0xa5,n);
                assert(gy430_card_read(0,o,got,n)&&!memcmp(want,got,n));
                ++checked;
            }
        const size_t tails[]={1,511,512,513,16385};
        for(size_t i=0;i<sizeof(tails)/sizeof(*tails);++i) {
            const size_t o=length-tails[i];
            assert(fseek(ref,(long)o,SEEK_SET)==0&&fread(want,1,tails[i],ref)==tails[i]);
            assert(gy430_card_read(0,o,got,tails[i])&&!memcmp(want,got,tails[i]));
        }
        assert(fclose(ref)==0&&checked>90&&!gy430_card_recover_requested());
        gy430_card_stats_t stats;gy430_card_stats(&stats);
        assert(stats.mounted&&stats.default16&&stats.read_bytes>0&&!stats.read_failures);
        assert(!gy430_card_read(0,length-10,got,11)&&gy430_card_recover_requested());
        assert(!gy430_card_read(0,0,got,1));
        assert(gy430_card_recover_pending()&&!gy430_card_default()&&!gy430_card_recover_requested());
        gy430_card_stats(&stats);
        assert(stats.recoveries==1&&stats.read_failures==1&&!stats.mounted);
        free(want);free(got);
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
    char back[6]={0};
    assert(gy430_card_read(1,4096,back,5)&&!memcmp(back,"video",5));
    assert(gy430_card_read(1,0,back,6)&&!memcmp(back,"header",6));
    return 0;
}
""",
        ["gy430_card.c"],
        ['-DGY_CARD_DIR="HACHI430"', *CARD_LIBS],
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


@pytest.mark.parametrize("io_buffer", [True, False])
def test_card_reads_match_stdio_at_sector_and_window_edges(tmp_path, card_test, io_buffer):
    build(tmp_path)
    env = {**os.environ} if io_buffer else {**os.environ, "NO_IO_BUFFER": "1"}
    card_test("1", "0", "read", env=env)
    # Boot verification takes the same aligned path, with and without a buffer.
    card_test("1", "0", env=env)


def test_resync_of_same_pack_replaces_damaged_media(tmp_path):
    """A card file can be damaged behind an intact header. Re-applying the same
    appearance must promote the newly staged bytes rather than reseal MEDIA.BIN."""
    write_card_mocks(tmp_path)
    (tmp_path / "HACHI430").mkdir()
    exe = compile_host(
        tmp_path,
        r"""
#include "gy430_card.h"
#include "pet_p4_raw_assets.h"
#include <assert.h>
#include <stdio.h>
#include <string.h>
#define CLIP "p4/idle.h264"
#define SIZE 20000U
static const char pack[]="0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef";
static unsigned char data[SIZE],back[SIZE];
static void stage(void) {
    char error[160],index[12],sum[17];
    unsigned long long h=0xcbf29ce484222325ULL;
    for(unsigned i=0;i<SIZE;++i){h^=data[i];h*=0x00000100000001b3ULL;}
    assert(pet_p4_raw_assets_prepare(SIZE,error,sizeof(error)));
    for(unsigned off=0,i=0;off<SIZE;off+=3000,++i) {
        snprintf(index,sizeof(index),"%u",i);
        assert(pet_p4_raw_assets_write_chunk(CLIP,index,data+off,SIZE-off<3000?SIZE-off:3000,error,sizeof(error)));
    }
    snprintf(sum,sizeof(sum),"%016llx",h);
    assert(pet_p4_raw_assets_finish_file(CLIP,SIZE,sum,error,sizeof(error)));
}
static void read_back(void) {
    uint32_t base;
    assert(pet_p4_raw_assets_locate(1,CLIP,SIZE,&base));
    assert(pet_p4_raw_assets_read_range(1,base,SIZE,0,back,16384));
    assert(pet_p4_raw_assets_read_range(1,base,SIZE,16384,back+16384,SIZE-16384));
}
int main(void) {
    char error[160],id[65];bool changed=false;
    for(unsigned i=0;i<SIZE;++i)data[i]=(unsigned char)(i*7U+3U);
    gy430_card_mount();assert(gy430_card_present());
    stage();
    assert(pet_p4_raw_assets_commit_observed(pack,error,sizeof(error),&changed)&&changed);
    FILE *f=fopen(GY_CUSTOM_DIR "/MANIFEST.JSN","wb");assert(f&&fputs("{}",f)>=0&&fclose(f)==0);
    assert(gy430_card_custom_seal(GY_CUSTOM_DIR "/MANIFEST.JSN"));
    read_back();assert(!memcmp(back,data,SIZE));
    uint32_t base;assert(pet_p4_raw_assets_locate(1,CLIP,SIZE,&base));
    f=fopen(GY_CUSTOM_DIR "/MEDIA.BIN","r+b");assert(f&&fseek(f,(long)base+100,SEEK_SET)==0);
    assert(fputc(data[100]^0xff,f)!=EOF&&fclose(f)==0);
    /* Boot would now reject the seal; the user applies the same appearance again. */
    assert(gy430_card_invalidate());
    stage();
    /* The old header still names this pack, which the commit used to trust... */
    assert(pet_p4_raw_assets_committed_pack_id_for_slot(1,id,sizeof(id))&&!strcmp(id,pack));
    read_back();assert(back[100]!=data[100]);
    /* ...so the GY commit must see the staged upload and promote it. */
    assert(pet_p4_raw_assets_staged_files()==1);
    assert(pet_p4_raw_assets_commit_observed(pack,error,sizeof(error),&changed)&&changed);
    assert(!pet_p4_raw_assets_staged_files());
    assert(gy430_card_custom_seal(GY_CUSTOM_DIR "/MANIFEST.JSN")&&gy430_card_custom_valid());
    read_back();assert(!memcmp(back,data,SIZE));
    return 0;
}
""",
        ["gy430_card.c", "pet_p4_raw_assets.c"],
        ['-DGY_CARD_DIR="HACHI430"', *CARD_LIBS],
    )
    subprocess.run([exe], check=True, cwd=tmp_path)
    commit = (ROOT / "main/pet_p4_protocol.c").read_text(encoding="utf-8")
    guard = commit.index("if(present&&pet_p4_raw_assets_staged_files())present=false;")
    assert commit.rindex("bool present=", 0, guard) < guard < commit.index(
        "pet_p4_raw_assets_commit_observed(next->pack_id", guard
    )


def test_side_bar_strokes(tmp_path):
    """Run the GY side-bar policy with the production gesture and pointer decoders."""
    exe = compile_host(
        tmp_path,
        r"""
#include "bsp/ydp430_geometry.h"
#include "pet_p4_touch_core.h"
#include <assert.h>
#include <string.h>
typedef struct { int gesture; bool cancelled, suppressed; } outcome_t;
/* Mirrors touch_task: blocked samples cancel the pointer and reset the decoder. */
static outcome_t stroke(const int (*pts)[2], int n) {
    outcome_t out={-1,false,false};
    bool blocked=false;
    pet_p4_touch_decoder_t d;pet_p4_touch_decoder_init(&d,48,700);
    pet_p4_pointer_decoder_t p;memset(&p,0,sizeof(p));
    pet_p4_touch_event_t ev;pet_p4_pointer_event_t pe;
    uint64_t t=1000;
    for(int i=0;i<n;++i,t+=15) {
        int ux=0,uy=0;
        if(!ydp430_touch_follow(&blocked,p.down,pts[i][0],pts[i][1],&ux,&uy)) {
            if(pet_p4_pointer_update(&p,false,false,ux,uy,t,&pe)&&pe.kind==PET_P4_POINTER_CANCEL)out.cancelled=true;
            pet_p4_touch_decoder_init(&d,48,700);out.suppressed=true;continue;
        }
        assert(ux>=0&&ux<640&&uy>=0&&uy<480);
        if(pet_p4_pointer_update(&p,true,true,ux,uy,t,&pe)&&pe.kind==PET_P4_POINTER_CANCEL)out.cancelled=true;
        (void)pet_p4_touch_decoder_update(&d,true,ux,uy,t,&ev);
    }
    if(pet_p4_touch_decoder_update(&d,false,d.current_x,d.current_y,t,&ev))out.gesture=(int)ev.gesture;
    return out;
}
int main(void) {
    /* Canvas spans panel y 80..719. An overshoot used to cancel the swipe. */
    static const int right[][2]={{240,400},{240,520},{240,640},{240,700},{240,760},{240,795}};
    static const int left[][2]={{240,400},{240,280},{240,160},{240,100},{240,40},{240,3}};
    static const int from_bar[][2]={{240,30},{240,200},{240,400},{240,600}};
    int ux,uy;assert(!ydp430_touch_to_canvas(240,760,&ux,&uy));
    outcome_t r=stroke(right,6),l=stroke(left,6),b=stroke(from_bar,4);
    assert(r.gesture==PET_P4_TOUCH_SWIPE_RIGHT&&!r.cancelled&&!r.suppressed);
    assert(l.gesture==PET_P4_TOUCH_SWIPE_LEFT&&!l.cancelled&&!l.suppressed);
    assert(b.gesture==-1&&b.suppressed);
    /* Clamping keeps the far edge of the stroke on the canvas edge. */
    bool blocked=false;
    assert(ydp430_touch_follow(&blocked,true,-5,799,&ux,&uy)&&ux==639&&uy==479);
    assert(ydp430_touch_follow(&blocked,true,500,0,&ux,&uy)&&ux==0&&uy==0);
    /* A bar contact stays blocked until the caller sees a release or its timeout. */
    assert(!ydp430_touch_follow(&blocked,false,240,10,&ux,&uy)&&blocked);
    assert(!ydp430_touch_follow(&blocked,false,240,400,&ux,&uy));
    blocked=false;
    assert(ydp430_touch_follow(&blocked,false,240,400,&ux,&uy)&&ux==320&&uy==239);
    return 0;
}
""",
        ["pet_p4_touch_core.c"],
    )
    subprocess.run([exe], check=True)
    touch = (ROOT / "main/pet_p4_touch.c").read_text(encoding="utf-8")
    task = touch[touch.index("static void touch_task(void *arg) {"):]
    stale = task.index("if (border_blocked && monotonic_ms() - last_contact_ms >= release_timeout_ms)")
    assert stale < task.index("if (!contact_ambiguous) {", stale)
    assert "ydp430_touch_follow(&border_blocked, pointer.down, x, y, &ui_x, &ui_y)" in task


def test_card_fallback_cancels_in_flight_reads():
    main = (ROOT / "main/pet_p4_main.c").read_text(encoding="utf-8")
    start = main.index("gy430_card_recover_requested()")
    assert start < main.index("pet_p4_renderer_cancel_asset_preparation();", start) < main.index(
        "gy430_card_recover_pending()", start
    )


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
