# SPDX-License-Identifier: GPL-2.0-or-later
"""tools/release.py: a changed build needs a new number and notes (no firmware needed)."""
import copy
import importlib.util
import shutil
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("release", ROOT / "tools/release.py")
release = importlib.util.module_from_spec(spec)
spec.loader.exec_module(release)


@pytest.fixture(scope="module")
def current():
    return release.state(ROOT)


def test_the_versions_on_the_site_have_notes(current):
    assert release.log_problems(current, release.changelog()) == []


def changed(tmp_path, current, path, edit):
    """The builds that count as changed after editing one file of a copy of the repository."""
    for name in ("vendor", "mods", "patcher.py"):
        source = ROOT / name
        if source.is_dir():
            shutil.copytree(source, tmp_path / name, ignore=shutil.ignore_patterns("__pycache__"))
        else:
            shutil.copy(source, tmp_path / name)
    file = tmp_path / path
    text = file.read_text(encoding="utf-8")
    assert edit(text) != text
    file.write_text(edit(text), encoding="utf-8")
    return [build_id for build_id, build in release.state(tmp_path).items()
            if release.differences(current[build_id], build)]


@pytest.mark.parametrize("path,edit,expected", [
    ("mods/flac/payload/decoder.c", lambda text: text + "\nint added;\n", ["normal", "development"]),
    ("mods/beat_jump/cdj850/payload/beat_jump.c", lambda text: text + "\nint added;\n", ["development"]),
    ("mods/sigpatch.py", lambda text: text + "\nADDED = 1\n", ["normal", "development"]),
    ("patcher.py", lambda text: text.replace('    "fast_prefill",\n)', ")", 1), ["normal", "development"]),
    ("mods/sigpatch.py", lambda text: text + "\n# only a comment\n", []),
    ("mods/flac/README.md", lambda text: text + "\nMore.\n", []),
    ("mods/panel_probe/cdj850/patch.py", lambda text: text + "\nADDED = 1\n", []),
    ("patcher.py", lambda text: text.replace('"name": "FLAC playback"', '"name": "FLAC"'), []),
], ids=["shared mod", "development mod", "patch code", "mod list", "comment", "readme", "unoffered mod", "site text"])
def test_what_counts_as_a_change(tmp_path, current, path, edit, expected):
    assert changed(tmp_path, current, path, edit) == expected


def test_a_changed_build_must_get_an_unused_higher_number(current):
    log = {"1.50": (), "1.51": ()}
    assert release.version_problems(current, log, current) == []
    new = copy.deepcopy(current)
    new["development"]["parts"]["mods/beat_jump/mod.conf"] = "changed"
    old_number = new["development"]["version"]
    assert "changed but is still " + old_number in release.version_problems(current, log, new)[0]
    used = release.used_versions(current, log)
    new["development"]["version"] = release.next_version(used)
    assert release.version_problems(current, log, new) == []
    for taken in ("1.14", max(used)):
        new["development"]["version"] = taken
        assert release.version_problems(current, log, new)


def test_next_version():
    assert release.next_version({"1.50", "1.51"}) == "1.52"
    assert release.next_version({"1.99"}) == "2.00"


@pytest.mark.parametrize("text", ["## 1.50\n", "## 1.50.1 Normal build, 2026-12-29\n",
                                  "## 1.50 Normal build, 2026-12-29\n- a\n## 1.50 Normal build, 2026-12-30\n- b\n"])
def test_malformed_or_repeated_headings_are_refused(text):
    with pytest.raises(ValueError):
        release.sections(text)


def test_missing_and_unwritten_notes_are_found(current):
    version, title = current["normal"]["version"], current["normal"]["title"]
    only = {"normal": current["normal"]}
    heading = f"## {version} {title}, 2026-12-29\n\n"
    assert release.log_problems(only, {})
    assert release.log_problems(only, release.sections(heading + release.TODO))
    assert release.log_problems(only, release.sections(heading.replace("Normal", "Development") + "- a"))
    assert release.log_problems(only, release.sections(heading + "- a")) == []
