# pycangui-a2l-gen

[![CI](https://github.com/davhodg/pycangui-a2l-gen/actions/workflows/ci.yml/badge.svg)](https://github.com/davhodg/pycangui-a2l-gen/actions/workflows/ci.yml)
[![release](https://img.shields.io/github/v/release/davhodg/pycangui-a2l-gen)](https://github.com/davhodg/pycangui-a2l-gen/releases)
![platform](https://img.shields.io/badge/platform-Windows%20%7C%20Linux%20%7C%20macOS-lightgrey)
![license](https://img.shields.io/badge/license-Apache--2.0-green)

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
and macOS, on x86-64 and ARM64: it carries a2ltool for each.

It needs pycangui with plugin API 3, which is in the release after 0.6.2; until then, pycangui
from master.

## Contributing

Setting up, the tests and making a release are in [CONTRIBUTING.md](CONTRIBUTING.md).

## Licence

Apache-2.0: see [LICENSE](LICENSE) and [NOTICE](NOTICE). a2ltool is MIT or Apache-2.0, by
Daniel Thaler; its licence files go into the plugin beside it.
