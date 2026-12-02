"""Windows first-flash launcher shared by the boards that carry the YDP430 panel.

Input: a delivery directory with one full-flash image and manifest per chip family.
Output: an offline check of that delivery, a read-only chip probe, or a verified
        full-chip write of the image that matches the connected chip.
Position: the one implementation; gy430_flash.py and pico430_flash.py bind a board
          and are the scripts that get packaged and frozen.
Sync: update with package_gy430.py, package_pico430.py and docs/PORTING.md.
"""

import argparse
import hashlib
import json
import sys
from dataclasses import dataclass
from pathlib import Path

from p4_image_compat import factory_revision_range, image_application_version

PACKAGE = (
    Path(sys.executable if getattr(sys, "frozen", False) else __file__).resolve().parent
)


@dataclass(frozen=True)
class Board:
    """What tells one board's delivery from another. A full flash is destructive,
    so every field is checked against the images before anything is written."""

    name: str  # typed by the user to confirm the write; also the manifest boardModel in lower case
    silk: str  # silkscreen the user is asked to compare
    flash_mib: int
    partition_layout: str
    description: str

    @property
    def model(self):
        return self.name.lower()

    @property
    def flash_bytes(self):
        return self.flash_mib * 1024 * 1024

    @property
    def flash_label(self):
        return f"{self.flash_mib}MB"


GY430 = Board(
    name="GY430",
    silk="ESP32-P4-GY",
    flash_mib=16,
    partition_layout="gy430-16m-ab-v1",
    description="Windows first-flash launcher for the ESP32-P4-GY 16 MiB profile.",
)
PICO430 = Board(
    name="PICO430",
    silk="ESP32-P4-Pico",
    flash_mib=32,
    partition_layout="p4-storage-plus2m-ota3m-appearance17m-v2",
    description="Windows first-flash launcher for the Waveshare ESP32-P4-Pico + YDP430BT009-V1 32 MiB profile.",
)


def checked_images(board, root):
    images = []
    for family in ("v1", "v3"):
        directory = root / family
        manifest = json.loads((directory / "pet-manager-p4-factory.json").read_bytes())
        data = (directory / "pet-manager-p4-factory.bin").read_bytes()
        lo, hi = factory_revision_range(data)
        app = data[0x10000:]
        project = app[80:112].split(b"\0", 1)[0]
        if (
            len(data) != board.flash_bytes
            or manifest["bytes"] != board.flash_bytes
            or manifest.get("flashSize") != board.flash_label
            or manifest.get("boardModel") != board.model
            or manifest.get("chipFamily") != family
            or manifest.get("partitionLayout", {}).get("id") != board.partition_layout
            or project != f"pet_p4_{board.model}_runtime".encode()
            or not image_application_version(app).endswith(f"-{board.model}")
            or (lo, hi) != (manifest["chipRevisionMin"], manifest["chipRevisionMax"])
            or (lo >= 300) != (family == "v3")
            or hashlib.sha256(data).hexdigest() != manifest["sha256"]
        ):
            raise ValueError(f"{family} 完整镜像与 {board.name} 清单不符，请重新解压烧录包")
        images.append((lo, hi, data))
        print(f"{family}  SHA-256 校验通过  {manifest['sha256']}")
    return images


def select_image(board, images, revision, flash_size):
    if flash_size != board.flash_label:
        raise ValueError(f"检测到 {flash_size} Flash，此包需要 {board.flash_mib} MB")
    for lo, hi, data in images:
        if lo <= revision <= hi:
            return data
    raise ValueError(f"此包不支持芯片修订 {revision // 100}.{revision % 100}")


def main(board):
    from serial.tools.list_ports import comports
    import esptool
    from esptool.cmds import attach_flash, detect_flash_size, run_stub, write_flash

    parser = argparse.ArgumentParser(description=board.description)
    parser.add_argument("--images", type=Path, default=PACKAGE / "images")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--check", action="store_true", help="仅离线验证交付镜像")
    group.add_argument(
        "--probe", action="store_true", help="读取所选核心板的芯片修订和 Flash 容量"
    )
    parser.add_argument("--port", help="例如 COM7")
    args = parser.parse_args()
    images = checked_images(board, args.images)
    if args.check:
        return
    ports = list(comports())
    for port in ports:
        print(port.device, port.description)
    port = args.port or input("输入核心板 USB-C 对应的 COM 端口（回车退出） ").strip()
    if not port:
        return
    if not args.probe:
        print(f"首次完整烧录会覆写这块核心板的全部 Flash。请核对 {board.silk} 丝印。")
        if input(f"确认烧录请输入 {board.name}，回车退出 ").strip() != board.name:
            return
    with esptool.detect_chip(port, baud=115200, connect_mode="default-reset") as rom:
        if rom.CHIP_NAME != "ESP32-P4":
            raise ValueError(f"所选端口连接的是 {rom.CHIP_NAME}，请检查核心板")
        revision = rom.get_chip_revision()
        device = run_stub(rom)
        attach_flash(device)
        capacity = detect_flash_size(device)
        data = select_image(board, images, revision, capacity)
        print(f"ESP32-P4 rev {revision // 100}.{revision % 100}，Flash {capacity}")
        if not args.probe:
            device.flash_set_parameters(board.flash_bytes)
            device.change_baud(460800)
            write_flash(device, [(0, data)], compress=True)
            if (
                device.flash_md5sum(0, len(data)).lower()
                != hashlib.md5(data).hexdigest()
            ):
                raise IOError("完整 Flash 写后校验失败")
            print(f"{board.flash_mib} MB 全片写后校验通过。")
        device.hard_reset()


def run(board):
    try:
        main(board)
    except (OSError, ValueError, KeyError, RuntimeError) as error:
        print(f"未完成：{error}", file=sys.stderr)
        sys.exit(1)
