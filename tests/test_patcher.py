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
        assert not (feature.get("emulatorOnly") and mods <= normal), feature["name"]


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
