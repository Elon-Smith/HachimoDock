"""Package verified GY430 factory, OTA and card assets for a Windows desktop."""

import argparse
import hashlib
import json
import shutil
import struct
import tempfile
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED

from build_factory_image import (
    FACTORY_IMAGE_NAME,
    FACTORY_MANIFEST_NAME,
    GY_FAMILIES,
    fnv1a64,
    sha256_file,
    slot_file_name,
)
from build_gy430_card import PROJECT, build as build_card
from gy430_flash import checked_images, select_image
from p4_image_compat import image_revision_range

GUIDE = PROJECT.parent / "docs/hardware/GY430-接线图.pdf"


def inspect_spiffs(data):
    # ESP-IDF generator format, little-endian, 512B pages / 4KiB blocks.
    # Follow the actual object-index references, including continuation indices.
    pages = [data[i : i + 512] for i in range(0, len(data), 512)]
    objects = {}
    for i, page in enumerate(pages):
        if i % 8 == 0 or page[4] != 0xF8:
            continue
        obj, span = struct.unpack_from("<HH", page)
        record = objects.setdefault(obj & 0x7FFF, {})
        if span in record:
            raise ValueError("duplicate SPIFFS index")
        record[span] = page
    files = {}
    for obj, index in objects.items():
        head = index[0]
        size = struct.unpack_from("<I", head, 8)[0]
        name = head[13:45].split(b"\0", 1)[0].decode("utf-8").lstrip("/")
        out = bytearray()
        for span in sorted(index):
            refs = index[span][(49 if span == 0 else 8) :]
            for n in range(0, len(refs) - 1, 2):
                if len(out) >= size:
                    break
                target = struct.unpack_from("<H", refs, n)[0]
                page = pages[target]
                if struct.unpack_from("<HHB", page) != (obj, len(out) // 507, 0xFC):
                    raise ValueError("SPIFFS page reference mismatch: " + name)
                out.extend(page[5:])
        if len(out) < size or name in files:
            raise ValueError("incomplete SPIFFS object: " + name)
        files[name] = bytes(out[:size])
    return files


def check_factory(build, config):
    data = (build / FACTORY_IMAGE_NAME).read_bytes()
    app = (build / "firmware.bin").read_bytes()
    if data[0x10000 : 0x10000 + len(app)] != app or 0x380000 - len(app) < 128 * 1024:
        raise ValueError("OTA image differs from factory or exceeds headroom budget")
    files = inspect_spiffs(data[0x720000:0xC00000])
    tree = {
        p.name: p.read_bytes()
        for p in (build / "factory-spiffs").iterdir()
        if p.is_file()
    }
    if (
        files != tree
        or files["bubble32-v1.fpk"]
        != (PROJECT / "assets/fonts/bubble32-v1.fpk").read_bytes()
    ):
        raise ValueError("factory SPIFFS files or font mismatch")
    catalog = json.loads(files["p4-miniapps-0.json"])
    ids = [x["widgetId"] for x in catalog["items"]]
    if len(ids) != 27 or ids != config["components"]["ids"]:
        raise ValueError("factory component inventory mismatch")
    manifest = json.loads(files[slot_file_name(0, "p4/manifest.json")])
    raw = data[0xC00000:]
    if raw[:8] != b"P4RAW01\0" or raw[24:88].decode() != manifest["packId"]:
        raise ValueError("internal pack identity mismatch")
    version, count, end = struct.unpack_from("<III", raw, 8)
    if (
        version != 1
        or count != 7
        or end > len(raw)
        or {f["family"] for f in manifest["families"]} != GY_FAMILIES
    ):
        raise ValueError("internal animation set mismatch")
    clips = (
        PROJECT
        / config["appearance"]["clipsDir"]
        / "p4-ready"
        / config["appearance"]["readyProfile"]
    )
    by_hash = {fnv1a64(f["path"]): f["path"] for f in manifest["families"]}
    for i in range(count):
        path_hash, offset, size, _ = struct.unpack_from("<QIIQ", raw, 88 + i * 24)
        if raw[offset : offset + size] != (clips / by_hash.pop(path_hash)).read_bytes():
            raise ValueError("factory video differs from original")
    return {
        "appBytes": len(app),
        "otaHeadroomBytes": 0x380000 - len(app),
        "chipRevisions": image_revision_range(app),
        "otaSha256": hashlib.sha256(app).hexdigest(),
        "factorySha256": hashlib.sha256(data).hexdigest(),
        "spiffsFiles": len(files),
        "spiffsFileBytes": sum(map(len, files.values())),
        "components": len(ids),
        "flashClips": count,
    }


def add_tree(z, base, prefix=""):
    for item in sorted(base.rglob("*")):
        if item.is_file():
            z.write(item, prefix + item.relative_to(base).as_posix())


def package(a):
    a.output.mkdir(parents=True, exist_ok=True)
    config = json.loads((PROJECT / "factory-config.json").read_bytes())
    report = {}
    with tempfile.TemporaryDirectory() as tmp:
        staging = Path(tmp)
        for family, build in (("v1", a.v1), ("v3", a.v3)):
            report[family] = check_factory(build, config)
            dest = staging / "flash/images" / family
            dest.mkdir(parents=True)
            for name in (FACTORY_IMAGE_NAME, FACTORY_MANIFEST_NAME):
                shutil.copy2(build / name, dest / name)
        images = checked_images(staging / "flash/images")
        for lo, hi, data in images:
            for rev in (lo, hi):
                if select_image(images, rev, "16MB") != data:
                    raise ValueError("revision selection mismatch")
        flash = staging / "flash"
        shutil.copy2(a.launcher, flash / "GY430-Flash.exe")
        shutil.copy2(GUIDE, flash / GUIDE.name)
        source = flash / "source"
        source.mkdir()
        for script in ("gy430_flash.py", "ydp430_flash.py", "p4_image_compat.py"):
            shutil.copy2(PROJECT / "tools" / script, source / script)
        from importlib.metadata import distribution

        for package in ("esptool", "pyinstaller"):
            dist = distribution(package)
            for item in dist.files or ():
                if (
                    ".dist-info/licenses/" in item.as_posix()
                    and dist.locate_file(item).is_file()
                ):
                    dest = flash / "licenses" / package / item.name
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(dist.locate_file(item), dest)
        shutil.copy2(PROJECT.parent / "LICENSE", flash / "HachimoDock-LICENSE.txt")
        (flash / "CH343P-串口驱动.url").write_bytes(
            b"[InternetShortcut]\r\nURL=https://www.wch.cn/downloads/CH343CDC_EXE.html\r\n"
        )
        (flash / "开始烧录.cmd").write_bytes(
            b'@echo off\r\ncd /d "%~dp0"\r\nGY430-Flash.exe\r\npause\r\n'
        )
        with ZipFile(
            a.output / "GY430-Windows-Flash.zip", "w", ZIP_DEFLATED, compresslevel=5
        ) as z:
            add_tree(z, flash)
        card = build_card(staging / "card")
        with ZipFile(
            a.output / "GY430-FAT32.zip", "w", ZIP_DEFLATED, compresslevel=4
        ) as z:
            add_tree(z, card.parent)
        config_assets = json.loads(
            (PROJECT.parent / "pc/src-tauri/tauri.conf.json").read_bytes()
        )["bundle"]["resources"]
        with ZipFile(
            a.output / "GY430-Windows-Desktop.zip", "w", ZIP_DEFLATED, compresslevel=4
        ) as z:
            for sub in (
                "authoring-runtime",
                "bridge",
                "builtin-clawpkgs",
                "dsh-bridge",
                "firmware",
                "licenses",
                "skills",
                "terrier-clips",
                "tools",
            ):
                base = a.resources / sub
                if not base.is_dir():
                    raise ValueError("missing released desktop resources: " + str(base))
                add_tree(z, base, sub + "/")
            z.write(PROJECT.parent / "THIRD_PARTY_NOTICES.md", "THIRD_PARTY_NOTICES.md")
            desktop = a.desktop
            if a.loader:
                # GNU ld emits separate Tauri and Rust manifests for the same
                # resource key. Give every language the same Win32 v6 controls
                # and long-path settings when producing the unsigned GNU build.
                from PyInstaller.utils.win32.winmanifest import (
                    create_application_manifest,
                    write_manifest_to_executable,
                )

                desktop = staging / "Hachimodock.exe"
                shutil.copy2(a.desktop, desktop)
                write_manifest_to_executable(str(desktop), create_application_manifest())
            z.write(desktop, "Hachimodock.exe")
            bootstrapper = a.resources / "$PLUGINSDIR/MicrosoftEdgeWebview2Setup.exe"
            if bootstrapper.is_file():
                z.write(bootstrapper, "tools/MicrosoftEdgeWebview2Setup.exe")
            if a.loader:
                z.write(a.loader, "WebView2Loader.dll")
            for family, build in (("v1", a.v1), ("v3", a.v3)):
                z.write(
                    build / "firmware.bin",
                    "firmware/esp32-p4/firmware-gy430-" + family + ".bin",
                )
            present = set(z.namelist())
            missing = [
                p
                for p in config_assets.values()
                if "." in Path(p).name
                and p not in present
                and not any(x.startswith(p.rstrip("/") + "/") for x in present)
            ]
            if missing:
                raise ValueError("missing desktop resources: " + repr(missing))
        shutil.copy2(GUIDE, a.output / GUIDE.name)
    report["cardClips"] = 16
    report["hardwareTested"] = False
    (a.output / "验收.json").write_text(
        json.dumps(report, indent=2) + "\n", encoding="utf-8"
    )
    deliverables = sorted(a.output.glob("GY430-*"))
    for f in deliverables:
        if f.suffix == ".zip":
            with ZipFile(f) as z:
                if z.testzip() is not None:
                    raise ValueError("ZIP CRC failure: " + str(f))
    (a.output / "SHA256SUMS.txt").write_text(
        "".join(sha256_file(f) + "  " + f.name + "\n" for f in deliverables),
        encoding="utf-8",
    )
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    for name in ("v1", "v3", "desktop", "resources", "launcher", "output"):
        p.add_argument("--" + name, type=Path, required=True)
    p.add_argument(
        "--loader", type=Path, help="x64 WebView2Loader.dll for a GNU desktop build"
    )
    package(p.parse_args())
