#!/usr/bin/env python3
"""Report what merging an upstream HachimoDock release into the YDP430 port involves.

  python firmware/tools/ydp430_upstream_check.py              # unmerged releases
  python firmware/tools/ydp430_upstream_check.py v0.1.292     # one release in detail

Run `git fetch upstream --tags` first. The check never touches the working
tree, the index or any ref: the trial merge is `git merge-tree`, which only
adds unreferenced objects to the object store. The sync procedure that uses
this report is in docs/PORTING.md.
"""
import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

RELEASE_TAG = re.compile(r"^v(\d+)\.(\d+)\.(\d+)$")
VERSION_LINE = re.compile(r"^custom_p4_project_version\s*=\s*(\S+)", re.M)

# Upstream areas where a change can break the panel, the board or the way the
# desktop client updates it, even when git merges the files cleanly.
RISK_AREAS = {
    "显示与触控": re.compile(
        r"^firmware/components/esp32_p4_wifi6_touch_lcd_4_3/|^firmware/main/pet_p4_(lcd|touch|display)"),
    "设备协议": re.compile(r"^firmware/main/pet_p4_protocol|^firmware/protocol\.md$"),
    "OTA、分区与 SDK 配置": re.compile(
        r"^firmware/main/pet_p4_ota|^firmware/partitions|^firmware/tools/preserving_ota|^firmware/config/"),
    "依赖清单与锁": re.compile(r"^firmware/main/idf_component\.yml$|^firmware/dependencies[^/]*\.lock$"),
    "构建配置": re.compile(r"^firmware/CMakeLists\.txt$|^firmware/platformio\.ini$|^firmware/scripts/platformio_"),
    "客户端板型识别与固件升级": re.compile(
        r"^pc/src-tauri/src/(usb_serial\.rs$|usb_serial/firmware|firmware_|lan_agent/ota)"
        r"|^pc/src/shell/DeviceContext(\.pure)?\.jsx?$"),
}
DEPENDENCY_AREA = "依赖清单与锁"


def git(repo, *args, codes=(0,)):
    result = subprocess.run(
        ["git", "-C", str(repo), *args], capture_output=True, text=True, encoding="utf-8")
    if result.returncode not in codes:
        raise RuntimeError(f"git {' '.join(args)} failed: {result.stderr.strip()}")
    return result


def lines(text):
    return [line for line in text.splitlines() if line.strip()]


def release_key(tag):
    match = RELEASE_TAG.match(tag)
    return tuple(int(part) for part in match.groups()) if match else None


def unmerged_releases(repo, branch):
    """Release tags newer than the newest release already in the branch.

    Upstream's early side releases never reach its main line; a version bound
    keeps them from showing up as pending forever.
    """
    merged = [t for t in lines(git(repo, "tag", "--list", "v*", "--merged", branch).stdout) if release_key(t)]
    floor = max((release_key(t) for t in merged), default=(-1,))
    pending = [t for t in lines(git(repo, "tag", "--list", "v*", "--no-merged", branch).stdout)
               if release_key(t) and release_key(t) > floor]
    return sorted(pending, key=release_key)


def tree_paths(repo, rev):
    return set(lines(git(repo, "ls-tree", "-r", "--name-only", rev).stdout))


def changed_paths(repo, old, new):
    return set(lines(git(repo, "diff", "--name-only", "--no-renames", old, new).stdout))


def project_version(repo, rev, path, suffix):
    try:
        text = git(repo, "show", f"{rev}:{path}").stdout
    except RuntimeError:
        return ""
    return next((v for v in VERSION_LINE.findall(text) if v.endswith(suffix)), "")


def trial_merge(repo, branch, tag):
    result = git(repo, "merge-tree", "--write-tree", "--name-only", "--no-messages", branch, tag, codes=(0, 1))
    # The first line is the merged tree; the conflicted paths follow.
    return lines(result.stdout)[1:] if result.returncode == 1 else []


def check_release(repo, branch, tag):
    base = git(repo, "merge-base", branch, tag).stdout.strip()
    upstream = changed_paths(repo, base, tag)
    port_owned = tree_paths(repo, branch) - tree_paths(repo, base)
    port_patched = changed_paths(repo, base, branch) - port_owned
    risks = {area: sorted(p for p in upstream if pattern.search(p)) for area, pattern in RISK_AREAS.items()}
    port_version = project_version(repo, branch, "firmware/boards/ydp430.ini", "-gy430")
    upstream_version = project_version(repo, tag, "firmware/platformio.ini", "-wifi6")
    return {
        "tag": tag,
        "base": base,
        "upstreamChanged": len(upstream),
        "portOwned": len(port_owned),
        "portPatched": len(port_patched),
        "bothChanged": sorted(upstream & port_patched),
        "portOwnedTouched": sorted(upstream & port_owned),
        "risks": {area: paths for area, paths in risks.items() if paths},
        "dependenciesChanged": bool(risks[DEPENDENCY_AREA]),
        "conflicts": trial_merge(repo, branch, tag),
        "portVersion": port_version,
        "upstreamVersion": upstream_version,
        "suggestedVersion": f"{upstream_version[:-len('-wifi6')]}-gy430" if upstream_version else "",
    }


def print_report(report):
    print(f"上游 {report['tag']}，上次同步点 {report['base'][:7]}")
    print(f"上游改动 {report['upstreamChanged']} 个文件；适配自有 {report['portOwned']} 个，"
          f"改过的原程序文件 {report['portPatched']} 个")
    if report["upstreamVersion"]:
        print(f"固件版本：上游 {report['upstreamVersion']}，适配 {report['portVersion']}，"
              f"建议改为 {report['suggestedVersion']}")
    sections = [
        ("试合并冲突", report["conflicts"]),
        ("上游与适配都改过的文件", report["bothChanged"]),
        ("上游改到了适配自有路径", report["portOwnedTouched"]),
    ]
    for title, paths in sections:
        print(f"\n{title}：{len(paths)}")
        for path in paths:
            print(f"  {path}")
    print("\n高风险区改动（即使合并无冲突也要逐个看）：")
    for area, paths in report["risks"].items():
        print(f"  {area}：{len(paths)}")
        for path in paths:
            print(f"    {path}")
    if report["dependenciesChanged"]:
        print("\n依赖清单或锁有变化：按 docs/PORTING.md“依赖锁”一节重新核对四个锁。")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("tag", nargs="?", help="upstream release tag to check, such as v0.1.292")
    parser.add_argument("--branch", default="dev", help="the port branch (default: dev)")
    parser.add_argument("--repo", default=Path(__file__).resolve().parents[2], type=Path)
    parser.add_argument("--json", action="store_true", help="print the result as JSON")
    args = parser.parse_args(argv)

    if not args.tag:
        pending = unmerged_releases(args.repo, args.branch)
        if args.json:
            print(json.dumps(pending))
        else:
            print("没有新的上游发布。" if not pending else "尚未合并的上游发布：" + "、".join(pending))
        return 0
    if not release_key(args.tag):
        parser.error(f"{args.tag} is not an upstream release tag like v0.1.292")
    report = check_release(args.repo, args.branch, args.tag)
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print_report(report)
    return 0


if __name__ == "__main__":
    sys.exit(main())
