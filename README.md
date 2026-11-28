# pycangui-a2l-gen

An A2L generator for [pycangui](https://github.com/davhodg/pycangui): a plugin that creates an
A2L file from the ECU's ELF, updates it after a rebuild, and checks it.

The work is done by [a2ltool](https://github.com/DanielT/a2ltool), which the plugin carries,
built from the release this repository's submodule is pinned to. The plugin is the pane over
it: which ELF, which A2L, which variables, and what a2ltool said.

The pane lists the ELF's variables in a tree, a structure's members under it, as a2ltool reads
them. Filter them by a regular expression, make the ones wanted measurements or
characteristics, and give each a conversion (factor and offset), a unit, limits and a
description. Then *Create*, *Update* (full, or addresses only) and *Check* (strict or not).

## The configuration, and making the A2L without pycangui

What goes into the A2L is kept in a file of a2ltool's own: the special comments it reads with
`--from-source`, in the format of Vector's ASAP2 Creator. By default it sits beside the A2L,
`demo.a2l` -> `demo_a2l.h`, one block per variable:

```c
/*
@@ SYMBOL = meas_battery_mv
@@ A2L_TYPE = MEASURE
@@ DATA_TYPE = UWORD [0 ... 15]
@@ CONVERSION = LINEAR 0.001 0 "V"
@@ DESCRIPTION = "Battery voltage"
@@ END
*/
```

Limits are physical, in the unit after the conversion. Beside it the pane keeps the whole
command as an a2ltool response file, `demo_a2l.args`, with paths as seen from that folder.
*Create* runs that file, and so can a build or a release, with no pycangui:

```
cd <the configuration's folder>
a2ltool @demo_a2l.args
```

That is `a2ltool --create --elffile <ELF> --from-source demo_a2l.h --update FULL --check --output
<A2L>`: the variables from the configuration, their addresses, types and array sizes from the
ELF, and the result checked. Keep both files with the ECU's source. a2ltool for the build
machine: its [releases](https://github.com/DanielT/a2ltool/releases), `cargo install a2ltool`,
or `pip install a2ltool`. The plugin carries 3.4.2.

The file can be edited by hand too. The pane edits only the blocks it writes, one symbol each
with the lines above. Anything else is left as it is and shown as written by hand: other
definitions, text outside the comments, and a block with a FORMULA or TABLE conversion.

## Installing

In pycangui, *Manage plugins*, *Check for plugins*, or install the zip from the
[releases](https://github.com/davhodg/pycangui-a2l-gen/releases). One zip serves Windows, Linux
and macOS: it carries a2ltool for each.

It needs pycangui with plugin API 3, which is in the release after 0.6.2; until then, pycangui
from master.

## Developing

```
git clone --recurse-submodules https://github.com/davhodg/pycangui-a2l-gen
python -m venv .venv
.venv/Scripts/python -m pip install -r requirements-dev.txt
.venv/Scripts/python build/build.py
.venv/Scripts/python -m pytest -n auto
```

`build/build.py` builds a2ltool with cargo (Rust 1.85 or later, for its 2024 edition) and puts
it, with its licence files, in `a2lgen/bin`, built to run on any computer of its kind: on
Windows with the C runtime linked in; on Linux against musl, statically (`rustup target add
x86_64-unknown-linux-musl` first); on macOS for Apple silicon and Intel joined into one program
(`rustup target add aarch64-apple-darwin x86_64-apple-darwin` first). a2ltool's own test files
are in Git LFS and are not needed.

- `a2lgen/`: the plugin, as pycangui loads it: `a2ltool.py` runs a2ltool, with its arguments in
  a response file so a long selection is not cut short by Windows' command line, and lists the
  ELF's variables; `config.py` reads and writes the configuration; `pane.py` is the pane.
- `external/a2ltool`: a2ltool, a submodule at a release tag, moved on purpose.
- `tests/`: a2ltool run as the plugin runs it, and the plugin in a pycangui window, on
  `tests/data/demo.elf` (built from `demo.c` by `gcc -g -O0`).

## Releasing

1. Set `VERSION` in `a2lgen/plugin.py`, commit and push.
2. Push an annotated tag `v<VERSION>`. The CI builds and tests a2ltool on each system, packs
   the three into `a2lgen-<VERSION>.zip` (`build/pack.py`), attests it and makes the release.
3. Write `plugins.json` from the release's zip and commit it -- the zip is not the same from
   one build to the next, so it is listed as released:

   ```
   gh release download v<VERSION> --pattern "*.zip" --dir dist
   python build/pack.py --list dist/a2lgen-<VERSION>.zip
   ```

## Licence

Apache-2.0: see [LICENSE](LICENSE) and [NOTICE](NOTICE). a2ltool is MIT or Apache-2.0, by
Daniel Thaler; its licence files go into the plugin beside it.
