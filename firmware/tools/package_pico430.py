"""Verify and package the Pico/YDP430 32 MiB full-flash images."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import struct
from importlib.metadata import distribution
from zipfile import ZipFile, ZIP_DEFLATED

from build_factory_image import FACTORY_IMAGE_NAME, FACTORY_MANIFEST_NAME, fnv1a64, slot_file_name
from package_gy430 import inspect_spiffs
from pico430_flash import checked_images, select_image
from p4_image_compat import image_revision_range

PROJECT = Path(__file__).resolve().parents[1]


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def verify(build, config):
    data = (build / FACTORY_IMAGE_NAME).read_bytes()
    app = (build / "firmware.bin").read_bytes()
    if len(data) != 0x2000000 or data[0x10000:0x10000+len(app)] != app:
        raise ValueError("factory/app mismatch")
    if 0x300000 - len(app) < 128*1024:
        raise ValueError("insufficient OTA headroom")
    files = inspect_spiffs(data[0x620000:0xF00000])
    tree = {p.name: p.read_bytes() for p in (build / "factory-spiffs").iterdir() if p.is_file()}
    if files != tree or files["bubble32-v1.fpk"] != (PROJECT / "assets/fonts/bubble32-v1.fpk").read_bytes():
        raise ValueError("SPIFFS or font verification failed")
    ids = [x["widgetId"] for x in json.loads(files["p4-miniapps-0.json"])["items"]]
    if len(ids) != 27 or ids != config["components"]["ids"]:
        raise ValueError("factory component list mismatch")
    manifest = json.loads(files[slot_file_name(0, "p4/manifest.json")])
    raw = data[0xF00000:0x1780000]
    version, count, end = struct.unpack_from("<III", raw, 8)
    if raw[:8] != b"P4RAW01\0" or raw[24:88].decode() != manifest["packId"]:
        raise ValueError("animation pack identity mismatch")
    if version != 1 or count != 16 or count != len(manifest["families"]) or end > len(raw):
        raise ValueError("animation count/bounds mismatch")
    clips = PROJECT / config["appearance"]["clipsDir"] / "p4-ready" / config["appearance"]["readyProfile"]
    paths = {fnv1a64(f["path"]): f["path"] for f in manifest["families"]}
    total = 0
    for i in range(count):
        hashed, offset, size, _ = struct.unpack_from("<QIIQ", raw, 88+i*24)
        if offset+size > len(raw) or raw[offset:offset+size] != (clips / paths.pop(hashed)).read_bytes():
            raise ValueError("animation differs from original")
        total += size
    if paths:
        raise ValueError("missing animation")
    return dict(appBytes=len(app), otaHeadroomBytes=0x300000-len(app),
                chipRevisions=image_revision_range(app), appSha256=sha(build / "firmware.bin"),
                factorySha256=sha(build / FACTORY_IMAGE_NAME), factoryBytes=len(data),
                spiffsFiles=len(files), spiffsFileBytes=sum(map(len, files.values())),
                factoryComponents=len(ids), originalFlashClips=count, originalVideoBytes=total)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--v1", type=Path, required=True)
    parser.add_argument("--v3", type=Path, required=True)
    parser.add_argument("--launcher", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--evidence", type=Path)
    a = parser.parse_args()
    a.output.mkdir(parents=True, exist_ok=True)
    root = a.output / "PICO430-Windows-Flash"
    root.mkdir(exist_ok=True)
    config = json.loads((PROJECT / "factory-config.json").read_bytes())
    report = {"date": "2026-12-02", "board": "Waveshare ESP32-P4-Pico",
              "panel": "YDP430BT009-V1", "hardwareTested": False,
              "sourceBase": "4e24d7be70b9", "source": str(PROJECT.parent),
              "physicalAcceptancePending": ["Pico USB first flash and boot", "cable/power check", "display", "touch", "audio", "desktop USB", "A/B update and rollback"]}
    if a.evidence:
        report["softwareChecks"] = json.loads(a.evidence.read_bytes())
    for family, build in (("v1", a.v1), ("v3", a.v3)):
        report[family] = verify(build, config)
        dest = root / "images" / family
        dest.mkdir(parents=True, exist_ok=True)
        for name in (FACTORY_IMAGE_NAME, FACTORY_MANIFEST_NAME, "firmware.bin", "firmware-budget.json", "firmware.stack-budget.json"):
            source = build / name
            if source.exists():
                shutil.copy2(source, dest / name)
    images = checked_images(root / "images")
    for low, high, data in images:
        for rev in (low, high):
            if select_image(images, rev, "32MB") != data:
                raise ValueError("chip-selection mismatch")
    shutil.copy2(a.launcher, root / "PICO430-Flash.exe")
    shutil.copy2(PROJECT.parent / "docs/hardware/PICO430.md", root / "使用说明.md")
    (root / "先读我.txt").write_text(
        "ESP32-P4-Pico + YDP430BT009-V1 专用固件，32 MB。\n"
        "可先将 Pico 裸板单独接 USB-C 烧录。断电后才可以插拔屏幕排线。\n"
        "运行 开始烧录.cmd，选择 COM 端口，核对 Pico 丝印后输入 PICO430。\n"
        "完整烧录会覆盖设置、自定义形象和组件。工具自动选择 v1/v3，并校验文件与写入结果。\n"
        "默认 16 段动画和 27 个组件内置，无需 TF 卡；Pico 无板载 Wi-Fi/蓝牙。\n"
        "目前仅完成软件验证，亮屏/触控等需实机验收。\n"
        "此前同一屏幕在 GY 上曾背光闪动、串口掉线；先排查排线与供电再接屏。\n"
        "详细接线、电平说明和构建记录见 使用说明.md 与 验证记录.json。\n",
        encoding="utf-8-sig")
    for name, flag in (("开始烧录.cmd", ""), ("仅检查文件.cmd", "--check"), ("仅查看芯片.cmd", "--probe")):
        (root / name).write_text('@echo off\nchcp 65001 >nul\ncd /d "%~dp0"\n"%~dp0PICO430-Flash.exe" '+flag+'\npause\n', encoding="utf-8", newline="\r\n")
    source = root / "source"
    source.mkdir(exist_ok=True)
    for name in ("pico430_flash.py", "ydp430_flash.py", "p4_image_compat.py", "package_pico430.py"):
        shutil.copy2(PROJECT / "tools" / name, source / name)
    for name in ("esptool", "pyinstaller"):
        dist = distribution(name)
        for item in dist.files or ():
            if ".dist-info/licenses/" in str(item).replace("\\", "/"):
                dest = root / "licenses" / name / Path(item).name
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(dist.locate_file(item), dest)
    (root / "验证记录.json").write_text(json.dumps(report, ensure_ascii=False, indent=2)+"\n", encoding="utf-8")
    checksums = "".join(sha(p)+"  "+p.relative_to(root).as_posix()+"\n" for p in sorted(root.rglob("*"))
                        if p.is_file() and p.name != "SHA256SUMS.txt")
    (root / "SHA256SUMS.txt").write_text(checksums, encoding="utf-8")
    archive = a.output / "PICO430-Windows-Flash.zip"
    with ZipFile(archive, "w", ZIP_DEFLATED, compresslevel=6) as z:
        for p in sorted(root.rglob("*")):
            if p.is_file():
                z.write(p, p.relative_to(root).as_posix())
    with ZipFile(archive) as z:
        if z.testzip():
            raise ValueError("ZIP CRC failure")
    (a.output / "SHA256SUMS.txt").write_text(sha(archive)+"  "+archive.name+"\n", encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    print(archive)


if __name__ == "__main__":
    main()
