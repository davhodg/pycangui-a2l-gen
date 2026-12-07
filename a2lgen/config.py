# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 davhodg
"""The configuration: which variables go into the A2L, and how, in a2ltool's own format.

It is a file of the special comments a2ltool reads with ``--from-source`` (the
format of Vector's ASAP2 Creator, which a2ltool takes), one block for each
variable::

    /*
    @@ SYMBOL = meas_battery_mv
    @@ A2L_TYPE = MEASURE
    @@ DATA_TYPE = UWORD [0 ... 15]
    @@ CONVERSION = LINEAR 0.001 0 "V"
    @@ DESCRIPTION = "Battery voltage"
    @@ END
    */

So a2ltool makes the A2L from it with no pycangui, in a build or a release:
the pane keeps a response file beside it with the whole command (see
``command``). Limits are physical, in the unit after the conversion. The
data type is required by the format; ``--update FULL`` then corrects it, the
address and an array's size from the ELF.

The pane reads and writes the blocks of one SYMBOL each, as it writes them.
Anything else in the file -- text outside comments, other definitions, a
symbol block with more in it than the pane edits -- is left as it was, and a
symbol defined there is shown as written by hand. Lines the pane does not edit
inside its own blocks (GROUP, EVENT, ...) are kept, after the ones it does.

Variables can also be taken by the section they are in, or by an address range:
a2ltool's ``--measurement-section`` and ``--characteristic-range`` and the like.
Those rules are kept in a comment of the pane's own, which a2ltool passes over,
and go into the response file as options::

    /* a2lgen rules: variables a2ltool takes by section or address range, from the .args file
    MEASUREMENT_SECTION .bss
    CHARACTERISTIC_RANGE 0x4000 0x4030
    */

A range takes the variables that start in it, up to but not including its end.
A variable in the configuration keeps what it says there; a rule that takes it
as the other kind makes a second one, which the pane warns of.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path

#: What a variable is in the A2L: a measurement, or a characteristic (a2ltool's PARAMETER).
KINDS = ("MEASURE", "PARAMETER")
#: The data types the format takes.
DATA_TYPES = ("UBYTE", "UWORD", "ULONG", "UINT64", "SBYTE", "SWORD", "SLONG", "INT64")
DATA_TYPES += ("FLOAT", "DOUBLE")
#: A2L data types, as a2ltool lists the ELF's variables, to the format's.
FROM_A2L = {name: name for name in DATA_TYPES[:8]} | {
    "A_UINT64": "UINT64",
    "A_INT64": "INT64",
    "FLOAT32_IEEE": "FLOAT",
    "FLOAT64_IEEE": "DOUBLE",
}

_COMMENT = re.compile(r"/\*.*?\*/", re.DOTALL)
#: A symbol's name, which the format lets be quoted, for other characters.
_SYMBOL = re.compile(r'SYMBOL\s*=\s*(?:"([^"\n]*)"|(\S+))')
#: A definition in // comments, one line each: the pane leaves those alone.
_LINE_SYMBOL = re.compile(r"//[ \t]*@@[ \t]*" + _SYMBOL.pattern)
_RANGE = re.compile(r"\[\s*(\S+?)\s*\.\.\.\s*(\S+?)\s*\]")
_LINEAR = re.compile(r'LINEAR\s+(\S+)\s+(\S+)\s+"([^"]*)"\s*$')
_UNIT = re.compile(r'"([^"]*)"\s*$')


#: How the pane's comment of rules starts.
RULES_MARK = "a2lgen rules:"
RULES_TITLE = (
    f"{RULES_MARK} variables a2ltool takes by section or address range, from the .args file"
)
#: Each kind as a rule's line and a2ltool's options have it.
RULE_WORDS = {"MEASURE": "MEASUREMENT", "PARAMETER": "CHARACTERISTIC"}
_RULE = re.compile(r"(MEASUREMENT|CHARACTERISTIC)_(SECTION\s+(\S+)|RANGE\s+(\S+)\s+(\S+))")


@dataclass(frozen=True)
class Rule:
    """Variables taken by a2ltool as one kind: those in a section, or, with no
    section, those that start from start up to but not including end."""

    kind: str
    section: str = ""
    start: int = 0
    end: int = 0

    def problem(self) -> str:
        if self.kind not in KINDS:
            return "a measurement or a characteristic"
        if self.section:
            return "" if re.fullmatch(r"\S+", self.section) else "a section's name has no spaces"
        if not 0 <= self.start < self.end <= 1 << 64:
            return "a range ends after it starts"
        return ""

    def line(self) -> str:
        word = RULE_WORDS[self.kind]
        if self.section:
            return f"{word}_SECTION {self.section}"
        return f"{word}_RANGE 0x{self.start:X} 0x{self.end:X}"

    def args(self) -> list[str]:
        option = f"--{RULE_WORDS[self.kind].lower()}"
        if self.section:
            return [f"{option}-section", self.section]
        return [f"{option}-range", f"0x{self.start:X}", f"0x{self.end:X}"]

    def picks(self, address: int, sections: dict[str, tuple[int, int]]) -> bool:
        """Whether a variable starting at address is taken, given the ELF's
        sections' bounds by name."""
        start, end = sections.get(self.section, (0, 0)) if self.section else (self.start, self.end)
        return start <= address < end


def _rules(comment: str) -> list[Rule] | None:
    """The rules in the pane's comment of them; None if it is not one, or has a
    line the pane did not write."""
    body = comment[2:-2]
    if not body.strip().startswith(RULES_MARK):
        return None
    out = []
    for line in body.strip().splitlines()[1:]:
        line = line.strip()
        if not line:
            continue
        found = _RULE.fullmatch(line)
        if found is None:
            return None
        word, _, section, start, end = found.groups()
        kind = "MEASURE" if word == "MEASUREMENT" else "PARAMETER"
        if section:
            rule = Rule(kind, section)
        else:
            try:
                rule = Rule(kind, start=int(start, 0), end=int(end, 0))
            except ValueError:
                return None
        if rule.problem():
            return None
        out.append(rule)
    return out


class _Rules:
    """Where the pane's comment of rules is in the file."""


def number(text: str) -> bool:
    """Whether the format takes this as a value: a decimal or 0x number."""
    try:
        float(text) if not text.lower().startswith(("0x", "-0x")) else int(text, 16)
    except ValueError:
        return False
    return True


@dataclass
class Item:
    """One variable, as the pane edits it. Values are kept as they were typed."""

    name: str
    kind: str = "MEASURE"
    data_type: str = "UBYTE"
    bitmask: str = ""
    low: str = ""
    high: str = ""
    factor: str = ""
    offset: str = ""
    unit: str = ""
    description: str = ""
    #: Lines of its block the pane does not edit, kept as they were.
    extra: list[str] = field(default_factory=list)

    def problem(self) -> str:
        """What is wrong with it for the format, or ''."""
        if self.kind not in KINDS:
            return f"{self.kind} is not a kind the pane writes"
        if self.data_type not in DATA_TYPES:
            return f"{self.data_type} is not a data type the format has"
        for what, value in (("minimum", self.low), ("maximum", self.high)):
            if value and not number(value):
                return f"the {what} is not a number"
        if bool(self.low) != bool(self.high):
            return "give both limits, or neither"
        if self.low and self.high and float_of(self.low) > float_of(self.high):
            return "the minimum is above the maximum"
        for what, value in (("factor", self.factor), ("offset", self.offset)):
            if value and not number(value):
                return f"the {what} is not a number"
        if self.factor and float_of(self.factor) == 0:
            return "the factor cannot be 0"
        for what, value in (("unit", self.unit), ("description", self.description)):
            if '"' in value or "\n" in value:
                return f"the {what} cannot hold a double quote or a new line"
        return ""

    def lines(self) -> list[str]:
        out = [f"SYMBOL = {self.name}", f"A2L_TYPE = {self.kind}"]
        data_type = " ".join(filter(None, (self.data_type, self.bitmask)))
        if self.low and self.high:
            data_type += f" [{self.low} ... {self.high}]"
        out.append(f"DATA_TYPE = {data_type}")
        if self.factor or self.offset:
            factor, offset = self.factor or "1", self.offset or "0"
            out.append(f'CONVERSION = LINEAR {factor} {offset} "{self.unit}"')
        elif self.unit:
            out.append(f'UNIT = "{self.unit}"')
        if self.description:
            out.append(f'DESCRIPTION = "{self.description}"')
        return [*out, *self.extra, "END"]

    def text(self) -> str:
        return "/*\n" + "".join(f"@@ {line}\n" for line in self.lines()) + "*/"


#: Each integer type's raw range.
RAW_RANGES = {
    "UBYTE": (0, 2**8 - 1),
    "UWORD": (0, 2**16 - 1),
    "ULONG": (0, 2**32 - 1),
    "UINT64": (0, 2**64 - 1),
    "SBYTE": (-(2**7), 2**7 - 1),
    "SWORD": (-(2**15), 2**15 - 1),
    "SLONG": (-(2**31), 2**31 - 1),
    "INT64": (-(2**63), 2**63 - 1),
    "FLOAT": (-3.4028234663852886e38, 3.4028234663852886e38),
    "DOUBLE": (-1.7976931348623157e308, 1.7976931348623157e308),
}


def type_limits(item: Item) -> tuple[str, str]:
    """The physical limits of the item's type: its raw range through its
    conversion. For the limit left empty when only the other is given."""
    low, high = RAW_RANGES[item.data_type]
    factor = float_of(item.factor) if item.factor and number(item.factor) else 1.0
    offset = float_of(item.offset) if item.offset and number(item.offset) else 0.0
    if factor == 1.0 and offset == 0.0 and isinstance(low, int):
        return str(low), str(high)
    ends = sorted((low * factor + offset, high * factor + offset))
    return tuple(f"{end:.10g}" for end in ends)


def float_of(text: str) -> float:
    return float(int(text, 16)) if text.lower().lstrip("-").startswith("0x") else float(text)


def _definitions(comment: str) -> list[str]:
    """The @@ lines of a comment, marker taken off."""
    out = []
    for line in comment[2:-2].splitlines():
        line = line.strip().lstrip("*").strip()
        if line.startswith("@@"):
            out.append(line[2:].strip())
    return out


def _name(symbol: re.Match) -> str:
    """The name a SYMBOL line gives, quoted or not."""
    return symbol.group(1) if symbol.group(1) is not None else symbol.group(2)


def _item(lines: list[str]) -> Item | None:
    """The block as an Item, if it is one symbol the pane can edit; else None."""
    if len(lines) < 3 or lines[-1] != "END" or "END" in lines[:-1]:
        return None
    head = re.fullmatch(r'SYMBOL\s*=\s*([^\s"]+)', lines[0])  # a quoted one is by hand
    kind = re.fullmatch(r"A2L_TYPE\s*=\s*(\S+)", lines[1])
    if head is None or kind is None or kind.group(1) not in KINDS:
        return None
    item = Item(head.group(1), kind.group(1))
    seen_type = False
    for line in lines[2:-1]:
        key, _, value = (part.strip() for part in line.partition("="))
        if key == "DATA_TYPE" and not seen_type:
            words = _RANGE.sub("", value).split()
            ranges = _RANGE.findall(value)
            if not words or words[0] not in DATA_TYPES or len(words) > 2 or len(ranges) > 1:
                return None
            item.data_type = words[0]
            item.bitmask = words[1] if len(words) == 2 else ""
            if ranges:
                item.low, item.high = ranges[0]
            seen_type = True
        elif key == "CONVERSION" and (linear := _LINEAR.fullmatch(value)):
            item.factor, item.offset, item.unit = linear.groups()
        elif key == "UNIT" and (unit := _UNIT.fullmatch(value)) and not item.unit:
            item.unit = unit.group(1)
        elif key == "DESCRIPTION" and value.startswith('"') and value.endswith('"'):
            item.description = value[1:-1]
        elif key in ("DATA_TYPE", "CONVERSION", "UNIT", "DESCRIPTION"):
            return None  # written in a way the pane does not edit: left to whoever wrote it
        else:
            item.extra.append(line)
    return item if seen_type else None


class Config:
    """A configuration file's contents: the pane's items, and the rest as it was."""

    def __init__(self, text: str = "") -> None:
        #: The file in order: text as it was, one of the pane's items, or where its rules go.
        self._parts: list[str | Item | _Rules] = []
        self.items: dict[str, Item] = {}
        #: Symbols defined in a way the pane leaves alone.
        self.by_hand: set[str] = set()
        #: Variables taken by section or address range.
        self.rules: list[Rule] = []
        #: Whether the comment of rules has been written in a way the pane leaves alone.
        self.rules_by_hand = False
        self._where_rules: _Rules | None = None
        written: dict[str, str] = {}
        at = 0
        for match in _COMMENT.finditer(text):
            if match.start() < at:
                continue  # the new line taken with the rules: no comment starts there
            if (rules := _rules(match.group())) is not None and self._where_rules is None:
                self._where_rules = _Rules()
                self._parts += [text[at : match.start()], self._where_rules]
                self.rules = rules
                at = match.end() + (text[match.end() : match.end() + 1] == "\n")
                continue
            if match.group()[2:].strip().startswith(RULES_MARK):
                self.rules_by_hand = True  # a second, or one the pane did not write
                continue
            lines = _definitions(match.group())
            item = _item(lines)
            if item is None or item.name in self.items:
                for line in lines:
                    if symbol := _SYMBOL.fullmatch(line):
                        self.by_hand.add(_name(symbol))
                continue
            self._parts.append(text[at : match.start()])
            self._parts.append(item)
            self.items[item.name] = item
            written[item.name] = match.group()
            at = match.end()
        self._parts.append(text[at:])
        for symbol in _LINE_SYMBOL.finditer(_COMMENT.sub("", text)):
            self.by_hand.add(_name(symbol))
        for name in self.by_hand & set(self.items):
            # Defined twice: both are left as they are, and a2ltool says what it makes of it.
            item = self.items.pop(name)
            self._parts[self._parts.index(item)] = written[name]

    @classmethod
    def read(cls, path: Path) -> Config:
        return cls(path.read_text(encoding="utf-8")) if path.is_file() else cls()

    def set(self, item: Item) -> None:
        if item.name in self.by_hand:
            raise ValueError(f"{item.name} is written by hand in the file")
        if item.name not in self.items:
            last = self._parts[-1] if self._parts else ""
            if isinstance(last, str) and last and not last.endswith("\n"):
                self._parts.append("\n")
            self._parts += [item, "\n"]
        else:
            self._parts[self._parts.index(self.items[item.name])] = item
        self.items[item.name] = item

    def remove(self, name: str) -> None:
        item = self.items.pop(name, None)
        if item is None:
            return
        at = self._parts.index(item)
        del self._parts[at]
        if at < len(self._parts) and isinstance(self._parts[at], str):
            # The new line after the block goes with it.
            self._parts[at] = self._parts[at].removeprefix("\n")

    def set_rules(self, rules: list[Rule]) -> None:
        if self.rules_by_hand:
            raise ValueError("the rules are written by hand in the file")
        if self._where_rules is None:
            last = self._parts[-1] if self._parts else ""
            if isinstance(last, str) and last and not last.endswith("\n"):
                self._parts.append("\n")
            self._where_rules = _Rules()
            self._parts.append(self._where_rules)
        self.rules = list(rules)

    def _rules_text(self) -> str:
        if not self.rules:
            return ""
        return "\n".join([f"/* {RULES_TITLE}", *(rule.line() for rule in self.rules), "*/"]) + "\n"

    def text(self) -> str:
        return "".join(
            part if isinstance(part, str)
            else self._rules_text() if isinstance(part, _Rules)
            else part.text()
            for part in self._parts
        )  # fmt: skip

    def write(self, path: Path) -> None:
        path.write_text(self.text(), encoding="utf-8", newline="\n")


def _relative(path: Path, folder: Path) -> str:
    """The path as seen from folder, if the two have a folder in common below the
    drive's root -- a project's, most likely, checked out together; else whole."""
    path, folder = Path(os.path.abspath(path)), Path(os.path.abspath(folder))
    try:
        common = Path(os.path.commonpath([path, folder]))
    except ValueError:  # on different drives
        return str(path)
    if common == Path(common.anchor):
        return str(path)
    return Path(os.path.relpath(path, folder)).as_posix()


def args_path(config: Path) -> Path:
    """The response file kept beside the configuration: ``x_a2l.h`` -> ``x_a2l.args``."""
    return config.with_suffix(".args")


def header(config: Path) -> str:
    """What a new configuration file starts with: what it is, and how it is used."""
    return (
        "/* Which variables go into the A2L, and how: special comments for a2ltool\n"
        "   (https://github.com/DanielT/a2ltool), kept by pycangui's A2L generator.\n"
        f"   The A2L is made from it, in this folder, by:  a2ltool @{args_path(config).name}\n"
        "*/\n\n"
    )


def command(
    config: Path, elf: Path, a2l: Path, base: Path | None = None, rules: list[Rule] | None = None
) -> list[str]:
    """a2ltool's arguments to make the A2L from the configuration, with paths as
    seen from the configuration's folder, where it is run: so the folder can be
    moved, or checked out elsewhere, and a build runs ``a2ltool @x_a2l.args``
    in it as the pane does.

    With a base A2L, a2ltool starts from it rather than from nothing: it holds
    what a2ltool cannot make -- the XCP block, memory segments and pages -- and
    the variables are added to it. Only the A2L made is written. The A2ML,
    which says how IF_DATA blocks such as XCP's are read, is put in if the base
    has none (a2ltool leaves one that is there alone).

    The rules, variables by section or address range, follow the configuration.
    """
    folder = config.parent
    start = ["--create"] if base is None else [_relative(base, folder), "--insert-a2ml"]
    return [
        *start,
        "--elffile",
        _relative(elf, folder),
        "--from-source",
        _relative(config, folder),
        *(arg for rule in rules or () for arg in rule.args()),
        "--update",
        "FULL",
        "--check",
        "--output",
        _relative(a2l, folder),
    ]
