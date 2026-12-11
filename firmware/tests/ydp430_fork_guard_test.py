"""Tripwires for the YDP430 port's small edits inside upstream files.

A merge that takes upstream's side of a conflict can drop one of these edits
without any build or test failing. Each check names what to put back; the
edit principles are in docs/PORTING.md.
"""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
FIRMWARE = ROOT / "firmware"


def source(path):
    return (ROOT / path).read_text(encoding="utf-8")


def active_conditions(text, needle):
    """Preprocessor conditions in force on the first line containing needle."""
    stack = []
    for line in text.splitlines():
        directive = line.strip()
        if re.match(r"#\s*if", directive):
            stack.append(directive)
        elif re.match(r"#\s*(else|elif)", directive) and stack:
            stack[-1] = f"{stack[-1]} / {directive}"
        elif re.match(r"#\s*endif", directive) and stack:
            stack.pop()
        if needle in line:
            return stack
    raise AssertionError(f"{needle!r} is gone")


def function_body(text, signature):
    start = text.index(signature)
    return text[start:text.index("\n}", start)]


def test_gy_builds_its_own_firmware_project():
    cmake = source("firmware/CMakeLists.txt")
    assert re.search(r'if\("\$ENV\{PET_P4_GY430\}" STREQUAL "1"\)\s*project\(pet_p4_gy430_runtime\)', cmake), (
        "firmware/CMakeLists.txt must name the GY project pet_p4_gy430_runtime; the board's "
        "OTA check refuses images from any other project")
    derive = re.search(r"if\((.*)\)\n(?:\s*#.*\n)*\s*idf_build_set_property\(COMPILE_DEFINITIONS PET_P4_PANEL_YDP430=1", cmake)
    assert derive and "PET_P4_GY430" in derive.group(1), (
        "firmware/CMakeLists.txt must derive PET_P4_PANEL_YDP430 from the GY board switch")


def test_board_refuses_images_from_other_projects_and_boards():
    ota = source("firmware/main/pet_p4_ota.c")
    assert "strcmp(image_desc.project_name, running_desc->project_name)" in ota, (
        "pet_p4_ota.c must refuse an image whose project name differs from the running one")
    assert re.search(r'#if PET_P4_GY430\s*\n\s*const char suffix\[\] = "-gy430";', ota), (
        "pet_p4_ota.c must require the -gy430 version suffix on GY updates")


def test_client_matches_gy_images_to_the_board():
    usb = source("pc/src-tauri/src/usb_serial.rs")
    gate = re.search(r'== Some\("gy430"\);\s*if identifies_board \|\| gy430 \{(.{0,400})', usb, re.S)
    assert gate and "image_version_matches(&descriptor.version)" in gate.group(1), (
        "usb_serial.rs must check the image version against a gy430 device before a USB update")


def test_board_and_panel_hooks_stay_in_upstream_files():
    assert re.search(r"^extra_configs\s*=.*boards/ydp430\.ini", source("firmware/platformio.ini"), re.M), (
        "firmware/platformio.ini must load boards/ydp430.ini through extra_configs")
    st7102 = source("firmware/components/esp32_p4_wifi6_touch_lcd_4_3/st7102.c")
    assert '#include "st7102_ydp430_init.h"' in st7102, (
        "st7102.c must include the YDP430 vendor init sequence")


def test_gy_reports_its_board_and_keeps_its_physical_controls():
    protocol = source("firmware/main/pet_p4_protocol.c")
    assert re.search(r'#if PET_P4_GY430\s*\n\s*static const char \*g_factory_board_model = "gy430";', protocol), (
        "pet_p4_protocol.c must report hardwareBoardModel gy430 on GY; the client picks images by it")
    for capability in ('"inputDoublePress", true', '"inputConfig", true', '"controls", controls'):
        conditions = active_conditions(protocol, capability)
        assert not any("PET_P4_GY430" in c for c in conditions), (
            f"pet_p4_protocol.c reports {capability} under {conditions}; GY has the keys and joystick")
    init = function_body(source("firmware/main/pet_p4_input.c"), "esp_err_t pet_p4_input_init(void) {")
    assert "PET_P4_GY430" not in init, "pet_p4_input_init must not skip the GY's keys and joystick"
