#!/usr/bin/env python3
"""Watch a YDP430 board over USB while someone uses the screen.

Sends only diagnostics/query, so it changes nothing on the board. Prints each
page change and every input/event the board reports (the on-screen Back key
reports control and event "screen.back"), and writes those together with the
boot, fault and touch counters to --output.

  python firmware/tools/ydp430_watch.py --usb-serial <bridge serial> --seconds 120 --output <file.json>

The desktop client cannot be connected at the same time: the port is exclusive.
"""
import argparse
import json
import sys
import time
import uuid
from pathlib import Path

INPUT_FIELDS = ("control", "event", "gesture", "action", "handledLocally", "page")


def input_entry(now, payload):
    return {"t": round(now, 2), **{key: payload.get(key) for key in INPUT_FIELDS}}


def status_sample(now, payload):
    runtime = payload.get("runtime", {})
    return {"t": round(now, 2), "page": runtime.get("screenPage"), "firmware": runtime.get("firmware"),
            "buildId": runtime.get("buildId"), "partition": runtime.get("runningPartition"),
            "imageState": runtime.get("imageState"), "uptimeMs": runtime.get("uptimeMs"),
            "bootCount": payload.get("bootCount"), "faultResetCount": payload.get("faultResetCount"),
            "touchDropped": runtime.get("touchDroppedEvents"), "touchHealth": runtime.get("touchHealth")}


def parse_line(line):
    """The JSON message in one serial line, or None for log text and noise."""
    at = line.find(b"{")
    if at < 0:
        return None
    try:
        message = json.loads(line[at:])
    except (ValueError, UnicodeError):
        return None
    return message if isinstance(message, dict) else None


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--usb-serial", required=True, help="serial number of the board's USB bridge")
    parser.add_argument("--seconds", type=float, default=120)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()

    import serial
    from serial.tools.list_ports import comports

    ports = [p.device for p in comports() if p.serial_number == args.usb_serial]
    if len(ports) != 1:
        raise SystemExit("Expected exactly one port with that USB serial number, found %d" % len(ports))
    link = serial.Serial(port=None, baudrate=4_000_000, timeout=.1, write_timeout=2)
    link.dtr = link.rts = False  # never pull the reset or boot lines
    link.port = ports[0]
    link.open()
    if sys.platform == "win32":
        link.set_buffer_size(rx_size=1024 * 1024, tx_size=65536)

    prefix = "ydp430-watch-" + uuid.uuid4().hex[:8]
    log = {"port": ports[0], "pages": [], "inputEvents": [], "samples": []}
    page = None
    pending = bytearray()
    start = time.monotonic()
    last_query = -10.0
    with link:
        link.write(b"\n")
        while time.monotonic() - start < args.seconds:
            now = time.monotonic() - start
            if now - last_query >= 0.5:
                request = {"topic": "diagnostics/query", "payload": {"requestId": f"{prefix}-{int(now * 10)}"}}
                link.write((json.dumps(request, separators=(",", ":")) + "\n").encode())
                last_query = now
            pending.extend(link.read(max(1, min(link.in_waiting, 65536))))
            while b"\n" in pending:
                line, _, rest = pending.partition(b"\n")
                pending = bytearray(rest)
                message = parse_line(line)
                if message is None:
                    continue
                topic, payload = message.get("topic"), message.get("payload") or {}
                if topic == "input/event":
                    entry = input_entry(now, payload)
                    log["inputEvents"].append(entry)
                    print("input", json.dumps(entry, ensure_ascii=False), flush=True)
                elif topic == "diagnostics/status" and str(payload.get("requestId", "")).startswith(prefix):
                    sample = status_sample(now, payload)
                    log["samples"].append(sample)
                    if sample["page"] != page:
                        page = sample["page"]
                        log["pages"].append({"t": sample["t"], "page": page})
                        print("page", sample["t"], page, flush=True)
    samples = log["samples"]
    log["summary"] = {"samples": len(samples), "first": samples[0] if samples else None,
                      "last": samples[-1] if samples else None}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(log, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print("summary", json.dumps(log["summary"], ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
