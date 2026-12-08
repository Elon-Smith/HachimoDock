"""Host checks for the YDP430 USB update and watch tools. No board is needed."""
import hashlib
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

import ydp430_usb_update  # noqa: E402
import ydp430_watch  # noqa: E402


def app_image(version, elf_byte):
    image = bytearray(4096)
    image[48:48 + len(version)] = version.encode()
    image[176:208] = bytes([elf_byte]) * 32
    return bytes(image)


def test_plan_names_the_image_and_the_firmware_it_replaces():
    new, old = app_image("0.7.124-p4-r313-pico430", 0x11), app_image("0.7.124-p4-r313-pico430", 0x22)
    plan = ydp430_usb_update.make_plan(new, old, ["COM7"], "p4-0123456789ab")
    assert plan == {
        "port": ["COM7"],
        "board": "p4-0123456789ab",
        "version": "0.7.124-p4-r313-pico430",
        "imageSha256": hashlib.sha256(new).hexdigest(),
        "imageBytes": 4096,
        "expectedRunningElf": "22" * 32,
        "candidateElf": "11" * 32,
    }


@pytest.mark.parametrize("ports", [[], ["COM7", "COM8"]])
def test_update_needs_exactly_one_matching_port(ports):
    with pytest.raises(ValueError, match="exactly one port"):
        ydp430_usb_update.make_plan(app_image("v", 1), app_image("v", 2), ports, "board")


def test_update_refuses_the_image_already_running():
    image = app_image("v", 1)
    with pytest.raises(ValueError, match="already"):
        ydp430_usb_update.make_plan(image, image, ["COM7"], "board")


def test_running_firmware_can_be_named_by_its_elf_digest():
    new = app_image("0.7.132-p4-r321-gy430", 0x11)
    plan = ydp430_usb_update.make_plan(new, "22" * 32, ["COM7"], "p4-0123456789ab")
    assert plan["expectedRunningElf"] == "22" * 32
    assert plan["candidateElf"] == "11" * 32
    with pytest.raises(ValueError, match="already"):
        ydp430_usb_update.make_plan(new, "11" * 32, ["COM7"], "board")


@pytest.mark.parametrize("digest", ["", "22" * 31, "AA" * 32, "zz" * 32])
def test_running_elf_digest_must_be_lowercase_sha256(digest):
    with pytest.raises(ValueError, match="64 lowercase hex"):
        ydp430_usb_update.make_plan(app_image("v", 1), digest, ["COM7"], "board")


def test_update_refuses_a_file_too_short_to_be_an_application():
    with pytest.raises(ValueError, match="Not an application image"):
        ydp430_usb_update.make_plan(b"\xe9" * 100, app_image("v", 2), ["COM7"], "board")


def test_watch_reads_messages_and_ignores_log_text():
    assert ydp430_watch.parse_line(b'I (12) boot: ready') is None
    assert ydp430_watch.parse_line(b'noise {"topic": "input/event"') is None
    assert ydp430_watch.parse_line(b'[1, 2]') is None
    assert ydp430_watch.parse_line(b'\x1b[0m{"topic":"input/event","payload":{}}') == {
        "topic": "input/event", "payload": {}}


def test_watch_records_the_back_key_and_the_health_counters():
    entry = ydp430_watch.input_entry(1.234, {"control": "screen.back", "event": "screen.back",
                                             "gesture": "short_press", "action": "page_back",
                                             "handledLocally": True, "extra": 1})
    assert entry == {"t": 1.23, "control": "screen.back", "event": "screen.back", "gesture": "short_press",
                     "action": "page_back", "handledLocally": True, "page": None}
    sample = ydp430_watch.status_sample(2.0, {
        "bootCount": 3, "faultResetCount": 0,
        "runtime": {"screenPage": "components", "buildId": "x+abc", "runningPartition": "ota_1",
                    "imageState": "valid", "touchHealth": {"pollErrors": 0}}})
    assert (sample["page"], sample["partition"], sample["bootCount"], sample["faultResetCount"]) == (
        "components", "ota_1", 3, 0)
    assert sample["touchHealth"] == {"pollErrors": 0}
