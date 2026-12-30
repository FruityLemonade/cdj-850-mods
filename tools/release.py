#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Version numbers, change notes and GitHub releases of the patcher's builds.

    python3 tools/release.py bump             new numbers for the builds you changed
    python3 tools/release.py check            fail if a changed build kept its number
    python3 tools/release.py notes 1.50       print the change notes of a version
    python3 tools/release.py publish --target SHA   release the versions that have none (CI)

bump and check compare the working tree with --base (default origin/main).
A build counts as changed when its list of mods, the source of one of them
or the code that puts them into the firmware differs. READMEs, tests, the
CDJ-350 side of a mod and the site do not count, and neither do comments in
Python files. vendor/ is left out: the hourly sync commits it to main by itself.
"""
import argparse
import ast
import datetime
import hashlib
import json
import re
import subprocess
import sys
import tarfile
import tempfile
from io import BytesIO
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SITE = "https://fruitylemonade.github.io/cdj-850-mods/"
HEADING = re.compile(r"^## ([1-9]\.[0-9]{2}) (\w+) build, ([0-9]{4}-[0-9]{2}-[0-9]{2})$")
TODO = "- TODO: say what changed for the person using the deck."
SOURCES = {".py", ".conf", ".bin", ".s", ".S", ".c", ".h", ".ld"}
# In every build, whatever its mods are.
SHARED = ("patch_main.py", "sigpatch.py", "dsppatch.py", "payloadbuild.py", "c850loader.py", "modelfw.py",
          "loader/mod.conf", "loader/cdj850", "payload", "players/cdj850.py")


# ---- What a build is made of

def _files(path):
    found = sorted(path.rglob("*")) if path.is_dir() else [path]
    return [file for file in found if file.is_file() and file.suffix in SOURCES
            and "__pycache__" not in file.parts and not file.name.startswith(("test", "c350"))]


def _digest(file):
    data = file.read_bytes()
    if file.suffix == ".py":
        data = ast.dump(ast.parse(data)).encode()
    return hashlib.sha256(data).hexdigest()


def tree_state(root):
    """{build id: {"title", "version", "parts": {name: digest}}} of the checkout at `root`.
    Runs in a process of its own (see state), since it imports that checkout's patcher."""
    root = Path(root)
    sys.path[:0] = [str(root / path) for path in (".", "vendor", "mods", "vendor/scripts/firmware")]
    import patcher
    shared = {}
    for name in SHARED:
        shared.update({str(file.relative_to(root)): _digest(file) for file in _files(root / "mods" / name)})
    for node in ast.parse((root / "patcher.py").read_text(encoding="utf-8")).body:
        if isinstance(node, ast.FunctionDef) and node.name in ("patch_update", "prebuilt_payload"):
            shared["patcher.py: " + node.name] = hashlib.sha256(ast.dump(node).encode()).hexdigest()
    result = {}
    for build_id, spec in patcher.BUILDS.items():
        parts = {**shared, "patcher.py: list of mods": " ".join(spec["mods"])}
        for mod in spec["mods"]:
            for name in ("mod.conf", "cdj850", "payload"):
                if (root / "mods" / mod / name).exists():
                    parts.update({str(file.relative_to(root)): _digest(file)
                                  for file in _files(root / "mods" / mod / name)})
        result[build_id] = {"title": spec["title"], "version": spec.get("version"), "parts": parts}
    return result


def state(root):
    run = subprocess.run([sys.executable, "-B", str(Path(__file__).resolve()), "_state", str(root)],
                         stdout=subprocess.PIPE, check=True)
    return json.loads(run.stdout)


def at_revision(revision):
    """(state, versions in the changelog) at a git revision."""
    archive = subprocess.run(["git", "archive", "--format=tar", revision], cwd=ROOT,
                             stdout=subprocess.PIPE, check=True).stdout
    with tempfile.TemporaryDirectory() as folder:
        with tarfile.open(fileobj=BytesIO(archive)) as tar:
            tar.extractall(folder)
        log = Path(folder) / "CHANGELOG.md"
        base_log = {}
        if log.exists():
            try:
                base_log = sections(log.read_text(encoding="utf-8"))
            except ValueError:
                base_log = {}
        return state(folder), base_log


# ---- The changelog

def sections(text):
    """{version: (build name, date, notes)} of CHANGELOG.md, newest first."""
    found, version = {}, None
    for line in text.splitlines():
        if line.startswith("## "):
            match = HEADING.match(line)
            if not match:
                raise ValueError(f"CHANGELOG.md: write headings like '## 1.50 Normal build, 2026-12-29', not {line!r}")
            version = match[1]
            if version in found:
                raise ValueError(f"CHANGELOG.md: {version} is there twice")
            found[version] = (match[2], match[3], [])
        elif version:
            found[version][2].append(line)
    return {version: (build, date, "\n".join(lines).strip()) for version, (build, date, lines) in found.items()}


def changelog():
    return sections((ROOT / "CHANGELOG.md").read_text(encoding="utf-8"))


def log_problems(current, log):
    """What is wrong with the notes of the versions the site offers now."""
    problems = []
    for build in current.values():
        version, title = build["version"], build["title"]
        if version not in log:
            problems.append(f"CHANGELOG.md has no notes for {version} ({title}).")
        elif f"{log[version][0]} build" != title:
            problems.append(f"CHANGELOG.md calls {version} the {log[version][0]} build, patcher.py the {title}.")
        elif not log[version][2] or "TODO" in log[version][2]:
            problems.append(f"Write the notes for {version} in CHANGELOG.md.")
    return problems


# ---- Did a build change without a new number?

def differences(old, new):
    names = old["parts"].keys() | new["parts"].keys()
    return sorted(name for name in names if old["parts"].get(name) != new["parts"].get(name))


def used_versions(base, base_log):
    return set(base_log) | {build["version"] for build in base.values() if build["version"]}


def version_problems(base, base_log, current):
    problems = []
    used = used_versions(base, base_log)
    for build_id, build in current.items():
        old, version = base.get(build_id), build["version"]
        if old and version == old["version"]:
            changed = differences(old, build)
            if changed:
                more = f" and {len(changed) - 5} more" if len(changed) > 5 else ""
                problems.append(f"The {build['title']} changed but is still {version}: {', '.join(changed[:5])}{more}.")
        elif used and version <= max(used):
            problems.append(f"The {build['title']} can't be {version}: numbers only go up, and {max(used)} is taken.")
    versions = [build["version"] for build in current.values()]
    if len(versions) != len(set(versions)):
        problems.append("Two builds have the same number.")
    return problems


def next_version(used):
    number = int(max(used).replace(".", "")) + 1
    if number > 999:
        raise SystemExit("No numbers left: the updater only knows D.DD.")
    return f"{number // 100}.{number % 100:02d}"


# ---- Commands

def check(base):
    current = state(ROOT)
    problems = version_problems(*at_revision(base), current) + log_problems(current, changelog())
    if problems:
        print("\n".join("error: " + problem for problem in problems))
        print("\n'python3 tools/release.py bump' gives a changed build its next number. See \"Releasing a build\" in README.md.")
        return 1
    print("Version numbers and change notes are fine: "
          + ", ".join(f"{build['title']} {build['version']}" for build in current.values()))
    return 0


def bump(base):
    old, old_log = at_revision(base)
    current = state(ROOT)
    used = used_versions(old, old_log)
    source = (ROOT / "patcher.py").read_text(encoding="utf-8")
    entries = []
    for build_id, build in current.items():
        if build_id not in old or build["version"] != old[build_id]["version"] or not differences(old[build_id], build):
            continue
        version = next_version(used | {other["version"] for other in current.values()})
        source, count = re.subn(r'("%s": \{\n(?:(?!    \}).*\n)*?        "version": )"[^"]*"' % build_id,
                                r'\g<1>"%s"' % version, source)
        if count != 1:
            raise SystemExit(f"Could not find the version of {build_id} in patcher.py.")
        print(f"{build['title']}: {build['version']} -> {version}")
        build["version"] = version
        entries.insert(0, f"## {version} {build['title']}, {datetime.date.today()}\n\n{TODO}\n")
    if not entries:
        print("No build needs a new number.")
        return 0
    text = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    first = text.index("\n## ") + 1
    (ROOT / "CHANGELOG.md").write_text(text[:first] + "\n".join(entries) + "\n" + text[first:], encoding="utf-8")
    (ROOT / "patcher.py").write_text(source, encoding="utf-8")
    print("Now write the notes in CHANGELOG.md.")
    return 0


def publish(target):
    listed = subprocess.run(["gh", "release", "list", "--limit", "1000", "--json", "tagName"],
                            cwd=ROOT, stdout=subprocess.PIPE, check=True)
    released = {release["tagName"] for release in json.loads(listed.stdout)}
    log = changelog()
    for build_id, build in reversed(state(ROOT).items()):
        version, tag = build["version"], "v" + build["version"]
        if tag in released:
            print(f"{tag} is already released")
            continue
        text = f"{log[version][2]}\n\nMake this update from Pioneer's v1.13 file with the [patcher]({SITE}).\n"
        kind = ["--latest"] if build_id == "normal" else ["--prerelease"]
        subprocess.run(["gh", "release", "create", tag, "--target", target, "--title", f"{build['title']} {version}",
                        "--notes-file", "-", *kind], cwd=ROOT, input=text.encode(), check=True)
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("check", "bump"):
        commands.add_parser(name).add_argument("--base", default="origin/main")
    commands.add_parser("notes").add_argument("version")
    commands.add_parser("publish").add_argument("--target", required=True)
    commands.add_parser("_state").add_argument("root")
    args = parser.parse_args()
    if args.command == "_state":
        print(json.dumps(tree_state(args.root)))
        return 0
    if args.command == "notes":
        print(changelog()[args.version][2])
        return 0
    if args.command == "publish":
        return publish(args.target)
    return (check if args.command == "check" else bump)(args.base)


if __name__ == "__main__":
    sys.exit(main())
