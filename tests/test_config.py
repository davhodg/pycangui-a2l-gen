# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 davhodg
"""The configuration file: read and written as a2ltool's source comments, and
made into an A2L by a2ltool alone, from the response file kept beside it."""

import re
import subprocess
from pathlib import Path

from a2lgen import a2ltool
from a2lgen.config import Config, Item, Rule, args_path, command, header, type_limits

ROOT = Path(__file__).resolve().parents[1]
ELF = Path(__file__).parent / "data" / "demo.elf"

BY_HAND = """\
#include "nothing.h"  /* text outside the pane's blocks stays */

/*
@@ SYMBOL = meas_position
@@ A2L_TYPE = MEASURE
@@ DATA_TYPE = SLONG
@@ CONVERSION = FORMULA "x*2" "mm"
@@ END
*/
"""


def block(item: Item) -> str:
    return item.text() + "\n"


def test_an_item_is_written_as_a2ltool_reads_it():
    item = Item("meas_battery_mv", "MEASURE", "UWORD", low="0", high="15", factor="0.001",
                unit="V", description="Battery voltage")  # fmt: skip
    assert item.lines() == [
        "SYMBOL = meas_battery_mv",
        "A2L_TYPE = MEASURE",
        "DATA_TYPE = UWORD [0 ... 15]",
        'CONVERSION = LINEAR 0.001 0 "V"',
        'DESCRIPTION = "Battery voltage"',
        "END",
    ]
    assert Item("x", unit="V").lines()[3] == 'UNIT = "V"'


def test_what_is_written_is_read_back_the_same():
    items = [
        Item("a", "MEASURE", "UWORD", low="-1", high="0x10", factor="2", offset="3", unit="rpm"),
        Item("b.c[1]", "PARAMETER", "FLOAT", description="d", extra=["GROUP = g"]),
        Item("e", "MEASURE", "UBYTE", bitmask="0x3f", unit="%"),
    ]
    config = Config()
    for item in items:
        config.set(item)
    again = Config(config.text())
    assert list(again.items.values()) == items
    assert again.text() == config.text()


def test_what_the_pane_does_not_edit_is_left_as_it_was():
    config = Config(BY_HAND)
    assert config.items == {} and config.by_hand == {"meas_position"}
    config.set(Item("meas_battery_mv", "MEASURE", "UWORD"))
    assert config.text().startswith(BY_HAND)
    config.remove("meas_battery_mv")
    assert config.text() == BY_HAND


def test_a_change_is_made_in_place_and_a_removal_takes_its_block():
    first, second = Item("a", data_type="UWORD"), Item("b", data_type="SWORD")
    config = Config("// top\n" + block(first) + "// middle\n" + block(second) + "// end\n")
    config.set(Item("a", data_type="UWORD", unit="V"))
    assert config.text().index('UNIT = "V"') < config.text().index("// middle")
    config.remove("a")
    assert config.text() == "// top\n// middle\n" + block(second) + "// end\n"


def test_a_symbol_written_twice_is_left_to_a2ltool():
    item = Item("a", data_type="UWORD")
    text = block(item) + block(Item("a", data_type="SWORD"))
    config = Config(text)
    assert "a" in config.by_hand and "a" not in config.items
    assert config.text() == text


def test_a_quoted_symbol_or_one_in_line_comments_is_by_hand():
    """The format allows both; the pane does not write them, so leaves them."""
    text = '/*\n@@ SYMBOL = "q"\n@@ A2L_TYPE = MEASURE\n@@ DATA_TYPE = UBYTE\n@@ END\n*/\n'
    text += "// @@ SYMBOL = s\n// @@ A2L_TYPE = MEASURE\n// @@ DATA_TYPE = UBYTE\n// @@ END\n"
    config = Config(text)
    assert config.by_hand == {"q", "s"} and config.items == {}
    assert config.text() == text


def test_problems_are_found_before_anything_is_written():
    assert Item("a", data_type="UWORD").problem() == ""
    for bad in (
        Item("a", data_type="WORD"),
        Item("a", low="1"),
        Item("a", low="2", high="1"),
        Item("a", low="x", high="1"),
        Item("a", factor="0"),
        Item("a", unit='"'),
    ):
        assert bad.problem(), bad


def test_the_command_has_paths_from_the_configurations_folder(tmp_path):
    config = tmp_path / "ecu" / "demo_a2l.h"
    args = command(config, tmp_path / "build" / "demo.elf", tmp_path / "ecu" / "demo.a2l")
    assert args_path(config).name == "demo_a2l.args"
    assert args[args.index("--elffile") + 1] == "../build/demo.elf"
    assert args[args.index("--from-source") + 1] == "demo_a2l.h"
    assert args[args.index("--output") + 1] == "demo.a2l"
    # Nothing in common but the drive: kept whole, not climbed to by "..".
    anchor = Path(tmp_path.anchor)
    far = anchor / "elsewhere" / "demo.elf"
    assert Path(command(config, far, config)[2]) == far


def test_a_new_configuration_says_how_it_is_used_and_holds_no_definitions(tmp_path):
    config = Config(header(tmp_path / "demo_a2l.h"))
    assert "a2ltool @demo_a2l.args" in config.text()
    assert config.items == {} and config.by_hand == set()


def test_a2ltool_alone_makes_the_a2l_from_the_files_the_pane_keeps(tmp_path):
    """As a build would: a2ltool on the response file, in its folder, no pycangui."""
    config = Config(BY_HAND)
    config.set(Item("meas_battery_mv", "MEASURE", "UWORD", low="0", high="15",
                    factor="0.001", unit="V"))  # fmt: skip
    config.set(Item("meas_motor.speed", "MEASURE", "UWORD"))
    config.set(Item("meas_flags", "MEASURE", "UBYTE"))
    config.set(Item("cal_table", "PARAMETER", "SWORD", low="-100", high="100"))
    folder = tmp_path / "ecu project"
    folder.mkdir()
    path = folder / "demo_a2l.h"
    config.write(path)
    a2l = folder / "demo.a2l"
    response = a2ltool.write_response(command(path, ELF, a2l), args_path(path))
    program = a2ltool.program(ROOT / "a2lgen")
    done = subprocess.run([str(program), f"@{response.name}"], cwd=folder, capture_output=True,
                          text=True, check=False, timeout=60)  # fmt: skip
    assert done.returncode == 0, done.stdout + done.stderr
    text = a2l.read_text(encoding="utf-8")
    battery = re.search(r"/begin MEASUREMENT meas_battery_mv.*?/end MEASUREMENT", text, re.S)
    assert battery and re.search(r"UWORD \S+ \S+ \S+ 0 15\b", battery.group())
    assert re.search(r'LINEAR "[^"]*" "V"\s+COEFFS_LINEAR 0.001 0', text)
    assert re.search(r"meas_flags.*?MATRIX_DIM 4", text, re.S), "the size from the ELF"
    assert re.search(r"/begin CHARACTERISTIC cal_table.*?-100 100", text, re.S)
    assert "/begin MEASUREMENT meas_position" in text, "and the block written by hand"


BASE = Path(__file__).parent / "data" / "base.a2l"


def test_with_a_base_a2l_a2ltool_starts_from_it(tmp_path):
    config = tmp_path / "ecu" / "demo_a2l.h"
    args = command(config, tmp_path / "demo.elf", tmp_path / "ecu" / "demo.a2l",
                   tmp_path / "ecu" / "base.a2l")  # fmt: skip
    assert args[0] == "base.a2l", "the input, as seen from the configuration's folder"
    assert "--create" not in args and "--insert-a2ml" in args
    assert "--create" in command(config, tmp_path / "demo.elf", tmp_path / "demo.a2l")


def test_a2ltool_alone_keeps_what_the_base_a2l_holds(tmp_path):
    """The XCP block, a memory segment and its pages, which a2ltool cannot make,
    come through from the base; the variables are added; the base is only read."""
    folder = tmp_path / "ecu"
    folder.mkdir()
    base = folder / "base.a2l"
    base.write_bytes(BASE.read_bytes())
    path = folder / "demo_a2l.h"
    config = Config(header(path))
    config.set(Item("meas_battery_mv", "MEASURE", "UWORD"))
    config.write(path)
    a2l = folder / "demo.a2l"
    response = a2ltool.write_response(command(path, ELF, a2l, base), args_path(path))
    program = a2ltool.program(ROOT / "a2lgen")
    done = subprocess.run([str(program), f"@{response.name}"], cwd=folder, capture_output=True,
                          text=True, check=False, timeout=60)  # fmt: skip
    assert done.returncode == 0, done.stdout + done.stderr
    text = a2l.read_text(encoding="utf-8")
    assert re.search(r"/begin XCP_ON_CAN .*CAN_ID_MASTER 0x7E0", text)
    assert re.search(r"/begin MEMORY_SEGMENT CAL\b", text)
    assert re.search(r"/begin PAGE 1\b", text)
    assert "/begin A2ML" in text, "put in, so the XCP block can be read"
    assert "/begin MEASUREMENT meas_battery_mv" in text
    assert base.read_bytes() == BASE.read_bytes(), "the base is not written"


def test_a_types_limits_are_its_range_through_the_conversion():
    assert type_limits(Item("a", data_type="UWORD")) == ("0", "65535")
    assert type_limits(Item("a", data_type="UWORD", factor="0.001")) == ("0", "65.535")
    assert type_limits(Item("a", data_type="SBYTE", factor="-1", offset="1")) == ("-126", "129")


def test_rules_are_kept_in_a_comment_of_their_own_and_read_back():
    rules = [Rule("MEASURE", ".bss"), Rule("PARAMETER", start=0x4000, end=0x4030)]
    config = Config(BY_HAND)
    config.set_rules(rules)
    text = config.text()
    assert text.startswith(BY_HAND)
    assert "MEASUREMENT_SECTION .bss" in text and "CHARACTERISTIC_RANGE 0x4000 0x4030" in text
    again = Config(text)
    assert again.rules == rules and not again.rules_by_hand
    assert again.text() == text
    assert again.by_hand == {"meas_position"} and again.items == {}
    again.set_rules([])
    assert again.text() == BY_HAND, "no rules, no comment"


def test_a_comment_of_rules_the_pane_did_not_write_is_left_alone():
    text = BY_HAND + "/* a2lgen rules: by hand\nMEASUREMENT_SECTION .bss\nsomething else\n*/\n"
    config = Config(text)
    assert config.rules == [] and config.rules_by_hand
    assert config.text() == text


def test_a_rules_problems_are_found_before_it_is_written():
    assert Rule("MEASURE", ".data").problem() == ""
    assert Rule("PARAMETER", start=0, end=1).problem() == ""
    for bad in (Rule("THING", ".data"), Rule("MEASURE", ". data"), Rule("MEASURE"),
                Rule("MEASURE", start=8, end=8)):  # fmt: skip
        assert bad.problem(), bad


def test_a_rule_picks_what_a2ltool_does():
    """From a range's start up to its end, not including it, as a2ltool does."""
    sections = {".data": (0x4000, 0x4030)}
    rule = Rule("PARAMETER", start=0x4010, end=0x4014)
    assert rule.picks(0x4010, {}) and not rule.picks(0x4014, {})
    assert Rule("MEASURE", ".data").picks(0x402F, sections)
    assert not Rule("MEASURE", ".data").picks(0x4030, sections)
    assert not Rule("MEASURE", ".nosuch").picks(0, sections)


def test_the_rules_go_into_the_command_after_the_configuration(tmp_path):
    config = tmp_path / "demo_a2l.h"
    rules = [Rule("MEASURE", ".bss"), Rule("PARAMETER", start=0x10, end=0x20)]
    args = command(config, tmp_path / "demo.elf", tmp_path / "demo.a2l", rules=rules)
    at = args.index("--from-source") + 2
    assert args[at : at + 5] == ["--measurement-section", ".bss",
                                 "--characteristic-range", "0x10", "0x20"]  # fmt: skip


def test_a2ltool_alone_takes_the_variables_the_rules_pick(tmp_path):
    folder = tmp_path / "ecu"
    folder.mkdir()
    path = folder / "demo_a2l.h"
    config = Config(header(path))
    config.set(Item("meas_battery_mv", "MEASURE", "UWORD", low="0", high="15"))
    config.set_rules([Rule("MEASURE", ".bss"), Rule("PARAMETER", start=0x4010, end=0x4014)])
    config.write(path)
    a2l = folder / "demo.a2l"
    response = a2ltool.write_response(command(path, ELF, a2l, rules=config.rules),
                                      args_path(path))  # fmt: skip
    program = a2ltool.program(ROOT / "a2lgen")
    done = subprocess.run([str(program), f"@{response.name}"], cwd=folder, capture_output=True,
                          text=True, check=False, timeout=60)  # fmt: skip
    assert done.returncode == 0, done.stdout + done.stderr
    text = a2l.read_text(encoding="utf-8")
    assert set(re.findall(r"/begin CHARACTERISTIC\s+(\S+)", text)) == {"cal_speed_limit"}
    measured = set(re.findall(r"/begin MEASUREMENT\s+(\S+)", text))
    assert {"meas_battery_mv", "meas_motor.speed", "meas_flags"} <= measured
    assert not any(name.startswith("cal_") for name in measured)
    battery = re.search(r"/begin MEASUREMENT meas_battery_mv.*?/end MEASUREMENT", text, re.S)
    assert re.search(r"UWORD \S+ \S+ \S+ 0 15\b", battery.group()), "the configuration's limits"
