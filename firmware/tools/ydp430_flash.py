"""Windows first-flash launcher for the Waveshare ESP32-P4-Pico + YDP430BT009-V1 32 MiB profile."""

import argparse
import hashlib
import json
import sys
from pathlib import Path

from p4_image_compat import factory_revision_range, image_application_version

FLASH_SIZE = 32 * 1024 * 1024
PACKAGE = (
    Path(sys.executable if getattr(sys, "frozen", False) else __file__).resolve().parent
)


def checked_images(root):
    images = []
    for family in ("v1", "v3"):
        directory = root / family
        manifest = json.loads((directory / "pet-manager-p4-factory.json").read_bytes())
        data = (directory / "pet-manager-p4-factory.bin").read_bytes()
        lo, hi = factory_revision_range(data)
        app = data[0x10000:]
        project = app[80:112].split(b"\0", 1)[0]
        if (
            len(data) != FLASH_SIZE
            or manifest["bytes"] != FLASH_SIZE
            or manifest.get("flashSize") != "32MB"
            or manifest.get("boardModel") != "pico430"
            or manifest.get("chipFamily") != family
            or manifest.get("partitionLayout", {}).get("id") != "p4-storage-plus2m-ota3m-appearance17m-v2"
            or project != b"pet_p4_pico430_runtime"
            or not image_application_version(app).endswith("-pico430")
            or (lo, hi) != (manifest["chipRevisionMin"], manifest["chipRevisionMax"])
            or (lo >= 300) != (family == "v3")
            or hashlib.sha256(data).hexdigest() != manifest["sha256"]
        ):
            raise ValueError(f"{family} 完整镜像与 PICO430 清单不符，请重新解压烧录包")
        images.append((lo, hi, data))
        print(f"{family}  SHA-256 校验通过  {manifest['sha256']}")
    return images


def select_image(images, revision, flash_size):
    if flash_size != "32MB":
        raise ValueError(f"检测到 {flash_size} Flash，此包需要 32 MB")
    for lo, hi, data in images:
        if lo <= revision <= hi:
            return data
    raise ValueError(f"此包不支持芯片修订 {revision // 100}.{revision % 100}")


def main():
    from serial.tools.list_ports import comports
    import esptool
    from esptool.cmds import attach_flash, detect_flash_size, run_stub, write_flash

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--images", type=Path, default=PACKAGE / "images")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--check", action="store_true", help="仅离线验证交付镜像")
    group.add_argument(
        "--probe", action="store_true", help="读取所选核心板的芯片修订和 Flash 容量"
    )
    parser.add_argument("--port", help="例如 COM7")
    args = parser.parse_args()
    images = checked_images(args.images)
    if args.check:
        return
    ports = list(comports())
    for port in ports:
        print(port.device, port.description)
    port = args.port or input("输入核心板 USB-C 对应的 COM 端口（回车退出） ").strip()
    if not port:
        return
    if not args.probe:
        print("首次完整烧录会覆写这块核心板的全部 Flash。请核对 ESP32-P4-Pico 丝印。")
        if input("确认烧录请输入 PICO430，回车退出 ").strip() != "PICO430":
            return
    with esptool.detect_chip(port, baud=115200, connect_mode="default-reset") as rom:
        if rom.CHIP_NAME != "ESP32-P4":
            raise ValueError(f"所选端口连接的是 {rom.CHIP_NAME}，请检查核心板")
        revision = rom.get_chip_revision()
        device = run_stub(rom)
        attach_flash(device)
        capacity = detect_flash_size(device)
        data = select_image(images, revision, capacity)
        print(f"ESP32-P4 rev {revision // 100}.{revision % 100}，Flash {capacity}")
        if not args.probe:
            device.flash_set_parameters(FLASH_SIZE)
            device.change_baud(460800)
            write_flash(device, [(0, data)], compress=True)
            if (
                device.flash_md5sum(0, len(data)).lower()
                != hashlib.md5(data).hexdigest()
            ):
                raise IOError("完整 Flash 写后校验失败")
            print("32 MB 全片写后校验通过。")
        device.hard_reset()


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, KeyError, RuntimeError) as error:
        print(f"未完成：{error}", file=sys.stderr)
        sys.exit(1)
