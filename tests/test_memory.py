# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 davhodg
"""The memory segments: read from and written into the base A2L, the rest of it
kept; started from the ELF's sections; and through a2ltool into the A2L that
pycangui's XCP pane reads."""

import subprocess
from pathlib import Path

from pycangui.xcp.a2l import A2l

from a2lgen import a2ltool
from a2lgen.config import Config, Item, args_path, command, header
from a2lgen.memory import Base, Segment, parse, sections, segment_name

ROOT = Path(__file__).resolve().parents[1]
DATA = Path(__file__).parent / "data"
ELF = DATA / "demo.elf"
BASE = DATA / "base.a2l"

CAL = Segment("CAL", "DATA", "FLASH", 0x20000000, 0x400, pages=2, description="calibration")
RAM = Segment("RAM", "VARIABLES", "RAM", 0x40000000, 0x1000)


def test_a_segment_written_is_read_back_the_same():
    for segment in (CAL, RAM, Segment("C", pages=1)):
        segment = Segment(segment.name, segment.kind, segment.memory, segment.address, 4,
                          segment.pages, segment.description)  # fmt: skip
        assert parse(segment.text(3)) == segment


def test_problems_are_found_before_anything_is_written():
    assert CAL.problem() == ""
    for bad in (
        Segment("1st", size=4),
        Segment("a b", size=4),
        Segment("A", kind="FAST", size=4),
        Segment("A", memory="DISK", size=4),
        Segment("A"),
        Segment("A", address=0xFFFFFFFF, size=2),
        Segment("A", size=4, pages=256),
        Segment("A", size=4, description='"'),
    ):
        assert bad.problem(), bad


def test_a_segment_written_any_other_way_and_the_rest_of_the_file_are_kept():
    base = Base.read(BASE)
    assert base.segments == [] and base.by_hand == ["CAL"], "it has a checksum"
    assert base.text() == base.original
    base.segments = [RAM]
    text = base.text()
    assert text.replace(RAM.text(0) + "\n", "") == base.original
    again = Base(text)
    assert again.segments == [RAM] and again.by_hand == ["CAL"]
    again.segments = []
    assert again.text() == base.original


def test_a_change_is_made_where_the_segments_were():
    first = Base.empty("demo")
    first.segments = [CAL, RAM]
    text = first.text().replace("    /end MOD_PAR", '      VERSION "1"\n    /end MOD_PAR')
    base = Base(text)
    assert base.segments == [CAL, RAM]
    base.segments = [RAM]
    changed = base.text()
    assert "MEMORY_SEGMENT CAL" not in changed and 'VERSION "1"' in changed
    assert changed.index("MEMORY_SEGMENT RAM") < changed.index('VERSION "1"')


def test_without_a_mod_par_one_is_made():
    text = 'ASAP2_VERSION 1 71\n/begin PROJECT p ""\n  /begin MODULE m ""\n  /end MODULE\n'
    text += "/end PROJECT\n"
    base = Base(text)
    assert base.readable and base.segments == []
    base.segments = [RAM]
    assert Base(base.text()).segments == [RAM]
    assert not Base("not an A2L").readable


def test_xcp_segments_are_numbered_after_those_written_by_hand():
    base = Base.read(BASE)
    base.segments = [RAM, CAL]
    text = base.text()
    assert "/begin SEGMENT 1 2 0 0 0" in text, "CAL by hand is 0"


def test_the_elfs_sections_are_offered_as_they_are_loaded():
    found = {s.name: s for s in sections(ELF)}
    assert found[".text"].kind == "CODE" and found[".text"].memory == "FLASH"
    assert found[".rodata"].kind == "DATA"
    assert found[".bss"].memory == "RAM" and found[".data"].memory == "RAM"
    assert ".debug_info" not in found and ".symtab" not in found, "not loaded"
    assert all(s.size > 0 for s in found.values())
    addresses = [s.address for s in sections(ELF)]
    assert addresses == sorted(addresses)
    assert sections(BASE) == [], "not an ELF"


def test_a_sections_name_is_made_one_a_segment_may_have():
    assert segment_name(".text", set()) == "text"
    assert segment_name(".note.gnu.build-id", set()) == "note_gnu_build_id"
    assert segment_name(".text", {"text", "text_2"}) == "text_3"
    assert segment_name(".9", set()) == "_9"


def test_the_segments_go_through_a2ltool_to_pycanguis_xcp_pane(tmp_path):
    """A base the pane wrote, made into an A2L by a2ltool alone, read by pycangui."""
    folder = tmp_path / "ecu"
    base_path = folder / "demo_base.a2l"
    base = Base.empty("demo")
    base.segments = [CAL, RAM]
    base.write(base_path)
    path = folder / "demo_a2l.h"
    config = Config(header(path))
    config.set(Item("meas_battery_mv", "MEASURE", "UWORD"))
    config.write(path)
    a2l = folder / "demo.a2l"
    response = a2ltool.write_response(command(path, ELF, a2l, base_path), args_path(path))
    done = subprocess.run([str(a2ltool.program(ROOT / "a2lgen")), f"@{response.name}"],
                          cwd=folder, capture_output=True, text=True, check=False,
                          timeout=60)  # fmt: skip
    assert done.returncode == 0, done.stdout + done.stderr
    read = A2l.load(str(a2l))
    segments = {s.name: s for s in read.memory_segments}
    assert (segments["CAL"].address, segments["CAL"].size) == (0x20000000, 0x400)
    assert segments["RAM"].memory.startswith("RAM")
    pages = read.pages["XCP"]
    assert [(p.segment_name, p.number, p.writable) for p in pages] == [
        ("CAL", 0, False),
        ("CAL", 1, True),
    ]
    assert [a.name for a in read.flash_areas()] == ["CAL"]
    assert read.find("meas_battery_mv") is not None
