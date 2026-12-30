# Contributing to CDJ-850 mods

Bug reports, test results from real decks, fixes and new mods are all welcome. This page covers where things go and what a pull request needs. The [README](README.md) explains what each mod does.

## Is this the right repository?

| Your change is about | Repository |
|---|---|
| CDJ-850 mods and the CDJ-850 patcher site | This one |
| CDJ-350 mods and the CDJ-350 patcher site | [cdj-350-mods](https://github.com/FruityLemonade/cdj-350-mods) |
| The emulator, and notes on how the players' hardware works | [cdj-850-emulator](https://github.com/FruityLemonade/cdj-850-emulator) |
| The computer app that plays a library over USB-B | [USBdjLink](https://github.com/FruityLemonade/USBdjLink) |

The CDJ-350 mods are developed separately. A fix here doesn't reach them by itself, so if yours touches code both decks use, such as the exFAT or FLAC core, mention it in the pull request.

## Report a problem

[Open an issue](https://github.com/FruityLemonade/cdj-850-mods/issues/new) with:

- what happened, what you expected, and the steps to make it happen again
- what **VERSION No.** shows in the **UTILITY** menu
- the file type and the USB stick (size and format)

"Works on my deck" is a useful report too.

## Set up

You need Python 3.11 or newer.

```sh
git clone https://github.com/FruityLemonade/cdj-850-mods.git
cd cdj-850-mods
python3 -m pip install -r requirements-dev.txt
python3 -m pytest tests
```

Many tests skip, because they need one of these:

- **The SH-2A toolchain**, to compile mods: `tools/sh_elf_toolchain.sh` builds it once.
- **The emulator**, to boot a patched deck: set `CDJ_EMULATOR` to a [cdj-850-emulator](https://github.com/FruityLemonade/cdj-850-emulator) checkout that is set up with your own firmware file.

If you change what a mod does, please run the tests with both. [Tests](README.md#tests) has the details.

## Where things go

| Path | What's in it |
|---|---|
| `mods/<name>/` | One folder per mod: `mod.conf` (its settings), usually a `README.md`, and `cdj850/patch.py` (what it changes) |
| `mods/<name>/cdj850/payload/` | The mod's C or assembly code, if it has any |
| `mods/payload/`, `mods/players/cdj850.py` | Code and addresses that several mods share |
| `tests/` | Tests, named `test_cdj850_<mod>.py` for a mod |
| `patcher.py` | Which mod is in which build, and what the site says about it |
| `web/` | The patcher site |
| `docs/` | Design notes and firmware notes |
| `vendor/` | Copied from the emulator. Don't edit it here: change it in the emulator repository, and it is synced from there |

## Add or change a mod

1. For something big, open an issue first, so nobody builds the same thing twice.
2. Follow [Adding a mod](docs/mods.md#adding-a-mod) for the folder and its files. The [modding reference](docs/cdj850-modding.md) has the memory map and the known hooks.
3. Add tests for what it does.
4. Add it to a build and describe it for the site, following the [site guide](docs/site-guide.md). New mods start in the development build.
5. Give the changed builds a new number, then write the notes in [CHANGELOG.md](CHANGELOG.md):

   ```sh
   python3 tools/release.py bump
   ```

   This compares your work with `origin/main`. In a fork, add this repository as `upstream`, run `git fetch upstream`, and add `--base upstream/main`. Changes to text, tests or the site alone don't need a number.

## Rules

- **Never commit Pioneer's firmware**, a patched update file, or anything else taken from them, such as a flash image. Don't attach them to issues either.
- **"Tested" means tested on a real CDJ-850.** The emulator doesn't count. Say exactly what you ran and where. "Not tested on a deck" is a fine answer.
- **Trust the code over the docs.** If you find a page that is wrong, fix it in the same pull request.
- **Start new source files** with an `SPDX-License-Identifier: GPL-2.0-or-later` comment, like the others.

## Open a pull request

Branch from `main` and keep each pull request to one topic. Two small ones are easier to review than one large one. Before you open it, run:

```sh
python3 -m pytest tests
python3 tools/release.py check
```

In the description, say:

- what changes for the person using the deck
- how you tested it: tests, emulator, or a real deck
- what is still open

GitHub runs the tests and the version check. Merging to `main` publishes the site and releases the builds, so only the owner merges.

By contributing, you agree that your work is released under this project's license, [GPL-2.0-or-later](LICENSE).
