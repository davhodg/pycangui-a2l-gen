# Contributing to pycangui-a2l-gen

Bug reports, fixes and features are welcome. The plugin follows
[pycangui's policy](https://github.com/davhodg/pycangui/blob/master/CONTRIBUTING.md#policy):
open an issue before a large change, one change per pull request, a test with every change, and
no proprietary material -- no A2L or ELF belonging to a company or product; the tests use
`tests/data/demo.elf`, built from `demo.c`. Security problems go through
[SECURITY.md](SECURITY.md), not a public issue.

Where it differs from pycangui:

- **No changelog.** A release's notes are made from what was merged since the last one.
- **Licensing.** Contributions are made under the Apache License 2.0, and every source file
  starts with its SPDX licence line.
- **a2ltool is not changed here.** A fix to a2ltool itself goes to
  [its project](https://github.com/DanielT/a2ltool); the plugin moves to a new release of it on
  purpose.

## How it is made

- `a2lgen/`: the plugin, as pycangui loads it: `a2ltool.py` runs a2ltool, with its arguments in
  a response file so a long selection is not cut short by Windows' command line, and lists the
  ELF's variables; `config.py` reads and writes the configuration; `pane.py` is the pane.
- `external/a2ltool`: a2ltool, a submodule at a release tag, moved on purpose.
- `tests/`: a2ltool run as the plugin runs it, and the plugin in a pycangui window, on
  `tests/data/demo.elf` (built from `demo.c` by `gcc -g -O0`).

## Setting up

```
git clone --recurse-submodules https://github.com/davhodg/pycangui-a2l-gen
python -m venv .venv
.venv/Scripts/python -m pip install -r requirements-dev.txt
.venv/Scripts/python build/build.py
.venv/Scripts/python -m pytest -n auto
.venv/Scripts/python -m ruff check .
.venv/Scripts/python -m ruff format .
```

On Linux and macOS the folder is `.venv/bin` rather than `.venv/Scripts`. pycangui, a test
dependency, is taken from its master branch.

`build/build.py` builds a2ltool with cargo (Rust 1.85 or later, for its 2024 edition) and puts
it, with its licence files, in `a2lgen/bin`, built to run on any computer of its kind: on
Windows with the C runtime linked in; on Linux against musl, statically (`rustup target add
x86_64-unknown-linux-musl` first, or `aarch64-unknown-linux-musl` on ARM); on macOS for Apple
silicon and Intel joined into one program (`rustup target add aarch64-apple-darwin
x86_64-apple-darwin` first). On Windows and Linux it is built for the computer's own processor,
x86-64 or ARM64, and named for it (`a2ltool-arm64.exe`, `a2ltool-linux-x86_64`). a2ltool's own
test files are in Git LFS and are not needed.

## Continuous integration

`.github/workflows/ci.yml` builds a2ltool and runs the lint and the tests on every push: the
latest Python on Windows, Linux and macOS, on Windows on ARM and ARM Linux too, and the oldest
supported Python on Linux. On a tag, the a2ltool each system and processor built and tested goes
into the release. On Windows on ARM a failing test run is let through, as PySide6 misbehaves
there; its a2ltool is still run before it is kept.

## Releasing

1. Set `VERSION` in `a2lgen/plugin.py`, commit and push.
2. Push an annotated tag `v<VERSION>`. The CI builds and tests a2ltool on each system, packs
   the five into `a2lgen-<VERSION>.zip` (`build/pack.py`), attests it and makes the release.
3. Write `plugins.json` from the release's zip and commit it -- the zip is not the same from
   one build to the next, so it is listed as released:

   ```
   gh release download v<VERSION> --pattern "*.zip" --dir dist
   python build/pack.py --list dist/a2lgen-<VERSION>.zip
   ```
