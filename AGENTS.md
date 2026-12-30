# Working in this repository

Mods for the Pioneer CDJ-850 and the website that patches them into the original firmware. [README.md](README.md) explains the layout and how to run the tests and build the site.

- **Adding or changing a mod, or any text on the patcher site: read [docs/site-guide.md](docs/site-guide.md) first and follow its checklist.** It covers which build a mod goes in, how to describe it, the tone, and what the owner has already decided.
- **Merging to `main` publishes the site and releases the builds.** Don't open or merge a pull request unless the owner asks.
- **Trust the code over the READMEs**, which can be out of date. Fix what you find wrong.
- **"Tested" means tested on a real CDJ-850.** The emulator doesn't count. Never write that something was tested if nobody did it.
- **A changed build needs a new number:** `python3 tools/release.py bump`, then notes in [CHANGELOG.md](CHANGELOG.md).
- **Never commit Pioneer's firmware**, or a patched update file.
- **Before you finish:** `python3 -m pytest tests` and `python3 tools/release.py check`.
