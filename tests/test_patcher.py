# SPDX-License-Identifier: GPL-2.0-or-later
"""The browser patcher's builds, feature list and version numbers (no firmware needed)."""
import hashlib
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "vendor"), str(ROOT / "mods"), str(ROOT / "vendor/scripts/firmware")]

import c850_repack  # noqa: E402
import patcher  # noqa: E402


def test_two_builds_and_development_extends_normal():
    assert list(patcher.BUILDS) == ["normal", "development"]
    normal, development = (set(spec["mods"]) for spec in patcher.BUILDS.values())
    assert normal < development == set(patcher.MODS)


def test_the_site_lists_every_mod():
    """A mod can have more than one entry: browse is both the played marks and the sorting."""
    assert {mod for feature in patcher.FEATURES for mod in feature["mods"]} == set(patcher.MODS) - set(patcher.UNLISTED)
    names = [feature["name"] for feature in patcher.FEATURES]
    assert len(names) == len(set(names))


def test_every_feature_is_in_the_right_builds():
    normal = set(patcher.BUILDS["normal"]["mods"])
    for feature, shown in zip(patcher.FEATURES, patcher.site_features()):
        mods = set(feature["mods"])
        assert mods <= normal or not mods & normal, feature["name"]      # never half in a build
        assert shown["builds"] == (["normal", "development"] if mods <= normal else ["development"])
        # "Every mod here has been tested on a real CDJ-850 and has no known issues."
        assert not (mods <= normal and feature.keys() & {"emulatorOnly", "danger"}), feature["name"]


# What docs/site-guide.md asks of an entry, as far as a test can tell.
LIMITS = {"name": 40, "card": 60, "what": 130, "use": 90, "note": 80, "danger": 80}


@pytest.mark.parametrize("feature", patcher.FEATURES, ids=lambda feature: feature["name"])
def test_a_feature_follows_the_site_guide(feature):
    required = {"group", "name", "mods", "what", "use"}
    assert required <= feature.keys() <= required | {"card", "switch", "emulatorOnly", "note", "danger"}
    assert not {"emulatorOnly", "danger"} <= feature.keys(), "danger already says more"
    for key, limit in LIMITS.items():
        text = feature.get(key, "x." if key in ("what", "use") else "x")
        assert text == text.strip() and len(text) <= limit, f"{key}: at most {limit} characters"
        assert text.endswith(".") == (key in ("what", "use")), f"{key}: full stop only after what and use"
        assert not re.search("[\u2014!;]" if key in ("what", "use") else "[\u2014!]", text), f"{key}: plain sentences"
    assert feature.get("switch", "X").isupper(), "switch: as the UTILITY menu shows it"


def test_the_build_cards_stay_short_and_miss_nothing_big():
    lines = {}
    for feature, shown in zip(patcher.FEATURES, patcher.site_features()):
        assert "card" in feature or feature["group"] == "Small fixes and extras", feature["name"]
        if "card" in feature:       # a shared line must not promise a mod the build doesn't have
            assert lines.setdefault(feature["card"], shown["builds"]) == shown["builds"], feature["name"]
    assert len(lines) <= 14


def test_features_stay_together_in_the_three_groups():
    groups = [feature["group"] for feature in patcher.FEATURES]
    assert [group for index, group in enumerate(groups) if group not in groups[:index]] == [
        "The big upgrades", "Better every day", "Small fixes and extras"]
    assert groups == sorted(groups, key=groups.index)


def test_the_site_does_not_link_to_the_manufacturer():
    page = "".join((ROOT / "web" / name).read_text(encoding="utf-8") for name in ("index.html", "app.mjs"))
    assert not re.search(r"https?://[^\s\"'<>]*(pioneer|alphatheta)", page + repr(patcher.FEATURES), re.I)


def test_each_build_has_its_own_version_that_installs_over_the_others():
    versions = [spec["version"] for spec in patcher.BUILDS.values()]
    for version in versions:
        assert re.fullmatch(r"[1-9]\.[0-9]{2}", version)
        others = {"1.13", "0.13", *versions} - {version}
        assert all(c850_repack.installs_over(version, running) for running in others)
        assert c850_repack.installs_over("1.13", version)       # stock goes back over it


@pytest.mark.parametrize("build_id", list(patcher.BUILDS))
def test_the_update_carries_the_version_of_its_build(monkeypatch, build_id):
    """Only the real patching is left out: it needs the firmware."""
    stock = c850_repack.set_version(bytes(0x60020), "1.13")
    seen = {}

    def patch(image, names, model, report, spans):
        report.update({name: ("applied",) for name in names})
        return image + b"x"

    def build_upd(stock, patched, version):
        seen["version"] = version
        return b"update"

    monkeypatch.setattr(patcher.modelfw, "main_file", lambda model: (None, hashlib.sha256(stock).hexdigest()))
    monkeypatch.setattr(patcher.repack, "unpack_main", lambda stock: b"")
    monkeypatch.setattr(patcher.patch_main, "patch", patch)
    monkeypatch.setattr(patcher.repack, "build_upd", build_upd)
    monkeypatch.setattr(patcher.validate, "verify", lambda *args: type("Checks", (), {"exit_code": 0}))
    assert patcher.patch_update(stock, build_id, lambda message: None) == b"update"
    assert seen["version"] == patcher.BUILDS[build_id]["version"]
