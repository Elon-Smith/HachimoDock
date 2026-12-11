"""Host checks for the upstream sync report, on throwaway git repositories."""
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

import ydp430_upstream_check as check  # noqa: E402

LCD = "firmware/main/pet_p4_lcd.c"


def git(repo, *args):
    return subprocess.run(
        ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.invalid",
         "-c", "commit.gpgsign=false", "-c", "tag.gpgsign=false", *args],
        check=True, capture_output=True, text=True, encoding="utf-8").stdout.strip()


def write(repo, files):
    for name, text in files.items():
        path = repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")


def commit(repo, files, message, tag=None):
    write(repo, files)
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", message)
    if tag:
        git(repo, "tag", tag)


@pytest.fixture
def repo(tmp_path):
    """Upstream `main` with an old side release, and a port branch `dev`."""
    git(tmp_path, "init", "-q", "-b", "main")
    commit(tmp_path, {
        LCD: "lcd\nupstream line\n",
        "firmware/main/other.c": "other\n",
        "firmware/platformio.ini": "custom_p4_project_version = 0.7.1-p4-r1-wifi6\n",
    }, "upstream 1", tag="v0.1.1")
    git(tmp_path, "checkout", "-q", "-b", "side")
    commit(tmp_path, {"side.txt": "old release\n"}, "side release", tag="v0.0.9")
    git(tmp_path, "checkout", "-q", "-b", "dev", "v0.1.1")
    commit(tmp_path, {
        LCD: "lcd\nydp430 hook\n",
        "firmware/boards/ydp430.ini": "custom_p4_project_version = 0.7.1-p4-r1-gy430\n",
    }, "port")
    git(tmp_path, "checkout", "-q", "main")
    commit(tmp_path, {
        LCD: "lcd\nupstream change\n",
        "firmware/main/other.c": "other 2\n",
        "firmware/main/idf_component.yml": "dependencies: {}\n",
        "firmware/platformio.ini": "custom_p4_project_version = 0.7.2-p4-r2-wifi6\n",
    }, "upstream 2", tag="v0.1.2")
    git(tmp_path, "checkout", "-q", "dev")
    return tmp_path


def test_pending_releases_skip_old_side_releases(repo):
    assert check.unmerged_releases(repo, "dev") == ["v0.1.2"]
    git(repo, "merge", "-q", "-X", "ours", "v0.1.2", "-m", "sync")
    assert check.unmerged_releases(repo, "dev") == []


def test_report_separates_port_files_and_finds_the_conflict(repo):
    head, status = git(repo, "rev-parse", "HEAD"), git(repo, "status", "--porcelain")
    report = check.check_release(repo, "dev", "v0.1.2")

    assert report["base"] == git(repo, "rev-parse", "v0.1.1")
    assert report["upstreamChanged"] == 4
    assert report["portOwned"] == 1
    assert report["portPatched"] == 1
    assert report["bothChanged"] == [LCD]
    assert report["portOwnedTouched"] == []
    assert report["conflicts"] == [LCD]
    assert report["risks"]["显示与触控"] == [LCD]
    assert report["risks"]["依赖清单与锁"] == ["firmware/main/idf_component.yml"]
    assert report["dependenciesChanged"] is True
    assert report["portVersion"] == "0.7.1-p4-r1-gy430"
    assert report["upstreamVersion"] == "0.7.2-p4-r2-wifi6"
    assert report["suggestedVersion"] == "0.7.2-p4-r2-gy430"
    # The check must leave the branch and the working tree as they were.
    assert git(repo, "rev-parse", "HEAD") == head
    assert git(repo, "status", "--porcelain") == status


def test_clean_release_has_no_conflicts(repo):
    git(repo, "checkout", "-q", "main")
    commit(repo, {"firmware/main/other.c": "other 3\n"}, "upstream 3", tag="v0.1.3")
    git(repo, "checkout", "-q", "dev")
    git(repo, "merge", "-q", "-X", "ours", "v0.1.2", "-m", "sync")

    report = check.check_release(repo, "dev", "v0.1.3")
    assert report["base"] == git(repo, "rev-parse", "v0.1.2")
    assert report["conflicts"] == []
    assert report["bothChanged"] == []
    assert report["risks"] == {}
    assert report["dependenciesChanged"] is False


def test_only_release_tags_are_checked(repo, capsys):
    with pytest.raises(SystemExit):
        check.main(["--repo", str(repo), "main"])
    assert check.main(["--repo", str(repo)]) == 0
    assert "v0.1.2" in capsys.readouterr().out
