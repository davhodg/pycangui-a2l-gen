# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 davhodg
"""The ECU's memory areas: MOD_PAR's MEMORY_SEGMENTs in the base A2L, and the
ELF's sections they can be started from.

a2ltool makes the variables and nothing about the memory, so the segments are
kept in the base A2L, which Create starts from. Each segment the pane writes is
one block, its XCP SEGMENT and PAGEs in it where it has calibration pages:

    /begin MEMORY_SEGMENT CAL "calibration" DATA FLASH INTERN 0x20000000 0x400 -1 -1 -1 -1 -1
      /begin IF_DATA XCP
        /begin SEGMENT 0 2 0 0 0
          /begin PAGE 0 ECU_ACCESS_WITH_XCP_ONLY ... XCP_WRITE_ACCESS_NOT_ALLOWED /end PAGE
          /begin PAGE 1 ECU_ACCESS_WITH_XCP_ONLY ... XCP_WRITE_ACCESS_WITH_ECU_ONLY /end PAGE
        /end SEGMENT
      /end IF_DATA
    /end MEMORY_SEGMENT

Page 0 is the reference page, which the master may not write; the others are
working pages. Each page is XCP_READ_ACCESS_WITH_ECU_ONLY. A segment written any
other way -- with a checksum, PGM_VERIFY, other IF_DATA -- is left as it is and
shown as written by hand, as is the rest of the file.
"""

from __future__ import annotations

import re
import struct
from dataclasses import dataclass
from pathlib import Path

#: MEMORY_SEGMENT's programming types and memory types, as ASAM MCD-2 MC has them.
KINDS = ("CODE", "DATA", "OFFLINE_DATA", "VARIABLES", "CALIBRATION_VARIABLES", "SERAM",
         "RESERVED", "EXCLUDE_FROM_FLASH")  # fmt: skip
MEMORIES = ("FLASH", "RAM", "EEPROM", "EPROM", "ROM", "REGISTER", "NOT_IN_ECU")
#: The most calibration pages a segment may have: XCP numbers them in a byte.
MOST_PAGES = 255

_IDENT = re.compile(r"[A-Za-z_][A-Za-z0-9_.\[\]]*")
_SEGMENT = re.compile(r"/begin\s+SEGMENT\b")
_PAGE = "/begin PAGE {} ECU_ACCESS_WITH_XCP_ONLY XCP_READ_ACCESS_WITH_ECU_ONLY {} /end PAGE"


def number(text: str) -> int | None:
    """An address or size as written: decimal or 0x hex; None if it is neither."""
    try:
        value = int(text.strip(), 0)
    except ValueError:
        return None
    return value if value >= 0 else None


@dataclass(frozen=True)
class Segment:
    name: str
    kind: str = "DATA"
    memory: str = "FLASH"
    address: int = 0
    size: int = 0
    #: Calibration pages: none for a segment that has no XCP SEGMENT.
    pages: int = 0
    description: str = ""

    def problem(self) -> str:
        """Why the segment cannot be written as it is; "" if it can."""
        if not _IDENT.fullmatch(self.name):
            return "a name is letters, digits and _, not starting with a digit"
        if self.kind not in KINDS or self.memory not in MEMORIES:
            return "not a kind or memory that A2L has"
        if self.size <= 0:
            return "the size is more than 0"
        if self.address + self.size > 1 << 32:
            return "past the end of a 32-bit address"
        if not 0 <= self.pages <= MOST_PAGES:
            return f"0 to {MOST_PAGES} pages"
        if '"' in self.description or "\\" in self.description:
            return 'no " or \\ in the description'
        return ""

    def text(self, number: int, indent: str = "      ") -> str:
        """The MEMORY_SEGMENT block, its XCP SEGMENT numbered as given."""
        lines = [
            f'/begin MEMORY_SEGMENT {self.name} "{self.description}" {self.kind} {self.memory} '
            f"INTERN 0x{self.address:X} 0x{self.size:X} -1 -1 -1 -1 -1"
        ]
        if self.pages:
            lines += ["  /begin IF_DATA XCP", f"    /begin SEGMENT {number} {self.pages} 0 0 0"]
            for page in range(self.pages):
                write = "NOT_ALLOWED" if page == 0 else "WITH_ECU_ONLY"
                lines.append("      " + _PAGE.format(page, f"XCP_WRITE_ACCESS_{write}"))
            lines += ["    /end SEGMENT", "  /end IF_DATA"]
        lines.append("/end MEMORY_SEGMENT")
        return "\n".join(indent + line for line in lines)


# --- reading A2L text ----------------------------------------------------------------------
_TOKEN = re.compile(r'"(?:[^"\\]|\\.|"")*"|/\*.*?\*/|//[^\n]*|/begin\s+(\w+)|/end\s+(\w+)', re.S)


@dataclass(frozen=True)
class Block:
    kind: str
    start: int
    end: int
    #: The blocks directly in it.
    inside: tuple[Block, ...]


def blocks(text: str) -> list[Block]:
    """The file's top-level /begin ... /end blocks, each with those in it;
    comments and strings skipped. An unmatched /end ends nothing."""
    stack: list[tuple[str, int, list[Block]]] = [("", 0, [])]
    for match in _TOKEN.finditer(text):
        begin, end = match.group(1), match.group(2)
        if begin:
            stack.append((begin, match.start(), []))
        elif end and len(stack) > 1 and stack[-1][0] == end:
            kind, start, inside = stack.pop()
            stack[-1][2].append(Block(kind, start, match.end(), tuple(inside)))
    return stack[0][2]


def _first(found: tuple[Block, ...] | list[Block], kind: str) -> Block | None:
    return next((block for block in found if block.kind == kind), None)


def _words(text: str) -> list[str]:
    """A block's text in words, a string as one; comments dropped."""
    text = re.sub(r"/\*.*?\*/|//[^\n]*", " ", text, flags=re.S)
    return re.findall(r'"(?:[^"\\]|\\.|"")*"|\S+', text)


def parse(text: str) -> Segment | None:
    """The segment a block of text is, if it is exactly what the pane writes."""
    words = _words(text)
    if len(words) < 14 or words[:2] != ["/begin", "MEMORY_SEGMENT"]:
        return None
    name, description, kind, memory, attribute = words[2:7]
    address, size = number(words[7]), number(words[8])
    if attribute != "INTERN" or words[9:14] != ["-1"] * 5 or address is None or size is None:
        return None
    if not description.startswith('"'):
        return None
    found = re.search(r"/begin SEGMENT \d+ (\d+)", " ".join(words[14:]))
    pages = int(found.group(1)) if found else 0
    segment = Segment(name, kind, memory, address, size, pages, description[1:-1])
    if segment.problem():
        return None
    return segment if _words(segment.text(0)) == _without_number(words) else None


def _without_number(words: list[str]) -> list[str]:
    """The words with the XCP SEGMENT's number made 0: the pane numbers them itself."""
    out = list(words)
    for i in range(len(out) - 2):
        if out[i : i + 2] == ["/begin", "SEGMENT"]:
            out[i + 2] = "0"
    return out


EMPTY = """\
ASAP2_VERSION 1 71
/begin PROJECT {name} ""
  /begin MODULE {name} ""
    /begin MOD_PAR ""
    /end MOD_PAR
  /end MODULE
/end PROJECT
"""


class Base:
    """The base A2L's text, with the segments the pane edits picked out of its
    MOD_PAR; the rest is kept as it was."""

    def __init__(self, text: str) -> None:
        self.original = text
        #: The pane's segments, in the file's order.
        self.segments: list[Segment] = []
        #: Segments written any other way, by name: kept, and shown.
        self.by_hand: list[str] = []
        self._spans: list[tuple[int, int]] = []
        self._mod_par: Block | None = None
        self._module: Block | None = None
        project = _first(blocks(text), "PROJECT")
        self._module = _first(project.inside, "MODULE") if project else None
        if self._module is None:
            return
        self._mod_par = _first(self._module.inside, "MOD_PAR")
        for block in self._mod_par.inside if self._mod_par else ():
            if block.kind != "MEMORY_SEGMENT":
                continue
            piece = text[block.start : block.end]
            segment = parse(piece)
            if segment is None:
                words = _words(piece)
                self.by_hand.append(words[2] if len(words) > 2 else "?")
            else:
                self.segments.append(segment)
                self._spans.append((block.start, block.end))

    #: The file's line ending, kept when it is written.
    newline = "\n"

    @classmethod
    def read(cls, path: Path) -> Base:
        raw = path.read_bytes()
        base = cls(raw.decode("utf-8").replace("\r\n", "\n"))
        if b"\r\n" in raw:
            base.newline = "\r\n"
        return base

    @classmethod
    def empty(cls, name: str) -> Base:
        name = re.sub(r"\W", "_", name) or "ecu"
        return cls(EMPTY.format(name=name if not name[0].isdigit() else f"_{name}"))

    @property
    def readable(self) -> bool:
        """Whether there is a MODULE to put segments in."""
        return self._module is not None

    def text(self) -> str:
        """The file with the pane's segments as they are now. Their XCP SEGMENTs
        are numbered after those written by hand that have one."""
        if self._module is None:
            return self.original
        text = self.original
        # XCP SEGMENTs elsewhere keep their numbers, which are taken first.
        mine = sum(len(_SEGMENT.findall(text, s, e)) for s, e in self._spans)
        written, number = [], len(_SEGMENT.findall(text)) - mine
        for segment in self.segments:
            written.append(segment.text(number))
            number += 1 if segment.pages else 0
        new = "\n".join(written)
        if self._spans:
            # In place of the first; the others go, each with its line.
            pieces, last = [], 0
            for i, (s, e) in enumerate(self._spans):
                s, e = _whole_lines(text, s, e)
                pieces.append(text[last:s])
                if i == 0:
                    pieces.append(new + "\n" if new else "")
                last = e
            return "".join(pieces) + text[last:]
        if not new:
            return text
        if self._mod_par is not None:
            at = text.rfind("/end", self._mod_par.start, self._mod_par.end)
            at = text.rfind("\n", 0, at) + 1
            return text[:at] + new + "\n" + text[at:]
        at = text.index("\n", self._module.start) + 1
        block = f'    /begin MOD_PAR ""\n{new}\n    /end MOD_PAR\n'
        return text[:at] + block + text[at:]

    def write(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(self.text(), encoding="utf-8", newline=self.newline)


def _whole_lines(text: str, start: int, end: int) -> tuple[int, int]:
    """A span grown to its whole lines, where nothing else is on them."""
    line = text.rfind("\n", 0, start) + 1
    if text[line:start].strip() == "":
        start = line
    after = text.find("\n", end)
    after = len(text) if after < 0 else after + 1
    if text[end:after].strip() == "":
        end = after
    return start, end


# --- the ELF's sections --------------------------------------------------------------------
@dataclass(frozen=True)
class Section:
    name: str
    address: int
    size: int
    #: The kind and memory a segment over it is started with.
    kind: str
    memory: str


_WRITE, _ALLOC, _EXEC = 0x1, 0x2, 0x4


def sections(path: Path) -> list[Section]:
    """The ELF's sections that are loaded into the ECU's memory, in address
    order; [] if it is not an ELF. Code is CODE in flash, what is written is
    VARIABLES in RAM, and the rest DATA in flash."""
    data = path.read_bytes()
    if data[:4] != b"\x7fELF" or len(data) < 52 or data[4] not in (1, 2) or data[5] not in (1, 2):
        return []
    wide, order = data[4] == 2, "<" if data[5] == 1 else ">"
    try:
        if wide:
            (shoff,) = struct.unpack_from(order + "Q", data, 0x28)
            shentsize, shnum, shstrndx = struct.unpack_from(order + "HHH", data, 0x3A)
            layout = order + "IIQQQQIIQQ"
        else:
            (shoff,) = struct.unpack_from(order + "I", data, 0x20)
            shentsize, shnum, shstrndx = struct.unpack_from(order + "HHH", data, 0x2E)
            layout = order + "IIIIIIIIII"
        headers = [struct.unpack_from(layout, data, shoff + i * shentsize) for i in range(shnum)]
        names_at = headers[shstrndx][4]
    except (struct.error, IndexError):
        return []
    found = []
    for name_at, _type, flags, address, _offset, size, *_ in headers:
        if not flags & _ALLOC or size == 0:
            continue
        end = data.find(b"\0", names_at + name_at)
        name = data[names_at + name_at : end].decode("ascii", "replace")
        if flags & _EXEC:
            found.append(Section(name, address, size, "CODE", "FLASH"))
        elif flags & _WRITE:  # .data and .bss alike
            found.append(Section(name, address, size, "VARIABLES", "RAM"))
        else:
            found.append(Section(name, address, size, "DATA", "FLASH"))
    return sorted(found, key=lambda s: (s.address, s.name))


def segment_name(section: str, taken: set[str]) -> str:
    """A segment's name made from a section's: ``.text`` -> ``text``, unique."""
    base = re.sub(r"[^A-Za-z0-9_]", "_", section).strip("_") or "segment"
    if base[0].isdigit():
        base = f"_{base}"
    name, n = base, 2
    while name in taken:
        name, n = f"{base}_{n}", n + 1
    return name
