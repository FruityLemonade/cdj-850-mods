# SPDX-License-Identifier: GPL-2.0-or-later
"""The browser patcher's builds, feature list and version-label rule (no firmware needed)."""
import hashlib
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


def test_default_label_goes_over_anything_and_stock_goes_back_over_it():
    label = c850_repack.mod_label("1.13")
    assert label == "0.13"
    assert all(c850_repack.installs_over(label, running) for running in ("1.13", "0.13", "1.14"))
    assert c850_repack.installs_over("1.13", label)


@pytest.mark.parametrize("label", ["1.13", "1.2", "abc"])
def test_labels_that_block_the_way_back_or_are_malformed_are_refused(monkeypatch, label):
    stock = c850_repack.set_version(bytes(0x60020), "1.13")
    monkeypatch.setattr(patcher.modelfw, "main_file", lambda model: (None, hashlib.sha256(stock).hexdigest()))
    with pytest.raises(ValueError):
        patcher.patch_update(stock, "normal", label, lambda message: pytest.fail("patching started"))
