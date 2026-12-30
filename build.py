#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Compile the two mod payloads and prepare a static site. No firmware input is needed.

    python3 build.py             the real site, needs the SH toolchain
    python3 build.py --preview   the page only: patching fails and nothing is counted
"""
import hashlib
import json
import os
import shutil
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

ROOT = Path(__file__).resolve().parent
VENDOR = ROOT / "vendor"
DIST = ROOT / "dist"

# The patcher zip keeps the old layout: launcher/, models/, mods/ and scripts/firmware/ side by
# side. Here mods/ is this repo's and the rest comes from vendor/.
sys.path[:0] = [str(VENDOR), str(ROOT / "mods"), str(VENDOR / "scripts/firmware")]
import patcher  # noqa: E402
import payloadbuild  # noqa: E402
from launcher.model import load  # noqa: E402
from sync_vendor import wanted  # noqa: E402


def package_engine(path, sources, preview=False):
    payload_mods = set(payloadbuild.payload_mods(patcher.MODEL))
    groups = sorted({
        tuple(sorted(set(spec["mods"]) & payload_mods))
        for spec in patcher.BUILDS.values()
    })
    with ZipFile(path, "w", compression=ZIP_DEFLATED) as archive:
        for source, name in sources:
            archive.writestr(ZipInfo(name), source.read_bytes(), compress_type=ZIP_DEFLATED)
        if preview:
            print("Preview: no payloads, patching will fail", flush=True)
            return
        with ProcessPoolExecutor(max_workers=2) as pool:
            for group, payload in zip(groups, pool.map(payloadbuild.build, groups)):
                if tuple(payload.mods) != group:
                    raise ValueError("Wrong payload returned for " + ", ".join(group))
                key = "payloads/" + "+".join(group)
                archive.writestr(ZipInfo(key + ".bin"), payload.blob, compress_type=ZIP_DEFLATED)
                archive.writestr(ZipInfo(key + ".json"), json.dumps(payload.symbols, sort_keys=True),
                                 compress_type=ZIP_DEFLATED)
    print(f"Packaged {len(groups)} payload builds", flush=True)


def main(preview=False):
    web = ROOT / "web"
    sources = [(ROOT / "patcher.py", "patcher.py")]
    mod_dirs = patcher.MODS.keys() | {"loader", "payload", "players"}
    collected = []
    for base, prefix in ((VENDOR, ""), (ROOT / "mods", "mods/")):
        for path in base.rglob("*"):
            if not path.is_file() or path.suffix not in {".py", ".conf", ".bin", ".s", ".S", ".c", ".h", ".ld"}:
                continue
            name = path.relative_to(base)
            if not all(wanted(Path(part)) for part in name.parts):
                continue
            if prefix and len(name.parts) > 1 and name.parts[0] not in mod_dirs:
                continue
            collected.append((path, prefix + name.as_posix()))
    sources += sorted(collected, key=lambda item: item[1])
    model = load(patcher.MODEL)
    config = {
        "stockVersion": model.fw_version,
        "stockHash": model.upd_sha256[0],
        "counterUrl": "" if preview else os.environ.get("PATCH_COUNTER_URL", "").strip(),
        "builds": [
            {"id": build_id, **{key: spec[key] for key in ("title", "version", "badge", "description")}}
            for build_id, spec in patcher.BUILDS.items()
        ],
        "features": patcher.site_features(),
    }
    stock_module = f"export default {json.dumps(config)};\n".encode("utf-8")
    DIST.mkdir(exist_ok=True)
    bundle = DIST / "patcher.zip"
    package_engine(bundle, sources, preview)
    assets = sorted(path for path in web.iterdir() if path.name != "index.html")
    fingerprint = hashlib.sha256(bundle.read_bytes())
    fingerprint.update(stock_module)
    for asset in assets:
        fingerprint.update(asset.read_bytes())
    key = fingerprint.hexdigest()[:12]
    output = DIST / "assets" / key
    output.mkdir(parents=True, exist_ok=True)
    bundle.replace(output / bundle.name)
    for asset in assets:
        shutil.copyfile(asset, output / asset.name)
    (output / "stock.mjs").write_bytes(stock_module)
    index = (web / "index.html").read_text(encoding="utf-8")
    (DIST / "index.html").write_text(index.replace("__ASSET_PATH__", f"./assets/{key}"), encoding="utf-8")
    shutil.copyfile(ROOT / "LICENSE", DIST / "LICENSE")
    (DIST / ".nojekyll").touch()
    print(f"Built assets/{key}", flush=True)


if __name__ == "__main__":
    if sys.argv[1:] not in ([], ["--preview"]):
        sys.exit(__doc__)
    main(preview=bool(sys.argv[1:]))
