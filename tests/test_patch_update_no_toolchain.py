# SPDX-License-Identifier: GPL-2.0-or-later
"""patch_update.py must refuse, and write nothing, when a requested patch cannot be applied
(a payload mod without the sh-elf toolchain), instead of writing an update that silently lacks it."""
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
from emu import EMU  # noqa: E402
sys.path.insert(0, str(ROOT / "mods"))
sys.path.insert(0, str(ROOT / "vendor" / "scripts" / "firmware"))

import patch_update  # noqa: E402
import payloadbuild  # noqa: E402

UPD = EMU / "C850MAIN.UPD"
pytestmark = pytest.mark.skipif(not UPD.is_file(), reason="C850MAIN.UPD is not present (needs CDJ_EMULATOR)")


@pytest.mark.parametrize("mod", ["flac", "hires", "hot_cues"])
def test_payload_patch_without_toolchain_fails_and_writes_nothing(tmp_path, monkeypatch, capsys, mod):
    monkeypatch.setattr(payloadbuild, "have_toolchain", lambda: False)
    monkeypatch.setenv("CDJ850_SH_ELF", str(tmp_path / "missing" / "sh-elf-"))
    monkeypatch.setattr(payloadbuild, "tool_prefix", lambda: str(tmp_path / "missing" / "sh-elf-"))
    out = tmp_path / "C850MAIN.UPD"
    monkeypatch.setattr(sys, "argv", ["patch_update.py", "--model", "cdj850", str(UPD), str(out), mod])
    with pytest.raises(SystemExit) as e:
        patch_update.main()
    assert "could not be applied" in str(e.value)
    assert not out.exists()
