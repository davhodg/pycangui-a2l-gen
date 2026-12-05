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

## Variables by section or range

For an ECU whose calibration data has a section of its own, variables can be taken by section
or by address range instead of one by one. On the *By section or range* tab, *Section* takes
all the variables in one of the ELF's sections. *Range* takes those that start in an address
range, up to but not including its end. It starts from a section's bounds, to be narrowed.
Each rule makes its variables measurements or characteristics. The tree marks the variables a
rule takes, and the *Variables* column shows how many each rule takes.

The rules are kept in the configuration, in a comment of the pane's own that a2ltool passes
over, and go into `demo_a2l.args` as a2ltool's options:

```c
/* a2lgen rules: variables a2ltool takes by section or address range, from the .args file
MEASUREMENT_SECTION .bss
CHARACTERISTIC_RANGE 0x4000 0x4030
*/
```

That is `--measurement-section .bss --characteristic-range 0x4000 0x4030`. A variable chosen
on the *Variables* tab keeps its conversion, unit and limits. If a rule takes it as the other
kind, a2ltool makes both, and the pane says which variables those are.

## A base A2L

a2ltool makes the variables, and nothing about the ECU itself: no XCP block (its identifiers,
DAQ, calibration pages) and no memory segments. Write those once in an A2L of your own, kept
with the ECU's source, and choose it as the *Base A2L*. *Create* then starts from it rather than
from nothing:

```
a2ltool base.a2l --insert-a2ml --elffile <ELF> --from-source demo_a2l.h --update FULL --check --output <A2L>
```

The variables are added to it, and the A2L the pane writes holds both. Create only reads the
base file. `--insert-a2ml` puts in the A2ML, which says how the XCP block is read, where the
base has none.

### Memory segments

The *Memory* tab edits the base file's memory segments (`MEMORY_SEGMENT` in `MOD_PAR`): name,
kind, memory, address, size and calibration pages. *From ELF* adds one over a section of the
ELF, with its address and size; *Add* adds one to fill in. With pages, the segment gets XCP's
`SEGMENT` and `PAGE` blocks. Page 0 is the reference page, which the master may not write; the
others are working pages. Each change is written into the base file straight away. With no
base file chosen, one is made beside the A2L, `demo.a2l` -> `demo_base.a2l`.

Only the segments the pane writes are changed. A segment written any other way, with a
checksum, say, is kept as it is and listed under the table, and so is the rest of the file.

## Installing

In pycangui's *Plugins* menu, from the plugin lists, or install the zip from the
[releases](https://github.com/davhodg/pycangui-a2l-gen/releases). It needs pycangui 0.7.0 or
later.

| System |
|---|
| Windows 10 or 11, x86-64 |
| Linux, x86-64, or ARM64 from version 0.3 |
| macOS, Apple silicon or Intel |

The zip carries a2ltool for each.

## Contributing

Setting up, the tests and making a release are in [CONTRIBUTING.md](CONTRIBUTING.md).

## Licence

Apache-2.0: see [LICENSE](LICENSE) and [NOTICE](NOTICE). a2ltool is MIT or Apache-2.0, by
Daniel Thaler; its licence files go into the plugin beside it.
