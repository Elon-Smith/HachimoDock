#!/usr/bin/env python3
"""Update the application of a YDP430 board over its USB serial port.

Windows entry for preserving_ota.upgrade(). The device writes the image to its
inactive OTA slot itself: the ROM downloader is never entered, settings and
user data are left alone, and the bootloader rolls back if the new image does
not confirm itself. First-time flashing of a blank board is ydp430_flash.py.

  python firmware/tools/ydp430_usb_update.py --usb-serial <bridge serial>
      --board <boardDeviceId> --image <new firmware.bin>
      --running-image <firmware.bin the board runs now> --output-dir <new dir>

The port is found by the USB bridge serial number, never by COM number.
"""
import argparse
import hashlib
import json
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent))


def describe_image(app):
    """Version, digest and ELF identity of an application image."""
    if len(app) < 208:
        raise ValueError("Not an application image")
    return {
        "version": app[48:80].split(b"\0")[0].decode(),
        "sha256": hashlib.sha256(app).hexdigest(),
        "bytes": len(app),
        # ESP image header + segment header + esp_app_desc_t.app_elf_sha256.
        "elf": app[176:208].hex(),
    }


def make_plan(image, running, ports, board):
    """Everything the update will use. Raises ValueError when it must not start."""
    candidate, current = describe_image(image), describe_image(running)
    plan = {"port": list(ports), "board": board, "version": candidate["version"],
            "imageSha256": candidate["sha256"], "imageBytes": candidate["bytes"],
            "expectedRunningElf": current["elf"], "candidateElf": candidate["elf"]}
    if len(ports) != 1:
        raise ValueError("Expected exactly one port with that USB serial number, found %d" % len(ports))
    if candidate["elf"] == current["elf"]:
        raise ValueError("The image is the one the board is said to run already")
    return plan


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--usb-serial", required=True, help="serial number of the board's USB bridge")
    parser.add_argument("--board", required=True, help="boardDeviceId the board must report")
    parser.add_argument("--image", type=Path, required=True)
    parser.add_argument("--running-image", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True, help="new directory for the before/after records")
    parser.add_argument("--dry-run", action="store_true", help="check the files and find the port; open nothing")
    args = parser.parse_args()

    from serial.tools.list_ports import comports
    import preserving_ota

    ports = [p.device for p in comports() if p.serial_number == args.usb_serial]
    try:
        plan = make_plan(args.image.read_bytes(), args.running_image.read_bytes(), ports, args.board)
    except ValueError as error:
        raise SystemExit(str(error))
    print(json.dumps(plan, indent=2))
    if args.dry_run:
        return

    args.output_dir.mkdir(parents=True, exist_ok=False)

    def save(name, value):
        with (args.output_dir / (name + ".json")).open("x", encoding="utf-8") as file:
            json.dump(value, file, indent=2, ensure_ascii=False)
            file.write("\n")

    save("plan", plan)
    opts = SimpleNamespace(port=ports[0], board=args.board, version=plan["version"], sha256=plan["imageSha256"],
                           image=args.image, expected_running_elf=plan["expectedRunningElf"],
                           output_dir=args.output_dir)
    link = preserving_ota.Link(ports[0])
    try:
        preserving_ota.upgrade(link, opts, save)
    finally:
        link.s.close()
    print("UPDATE CONFIRMED")


if __name__ == "__main__":
    main()
