# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 davhodg
"""The plugin in a pycangui window, running the a2ltool it carries.

Installed as somebody would install it, from the plugin folder. Needs a2ltool
built into it: python build/build.py.
"""

import re
import shutil
import time
from pathlib import Path

import pytest
from pycangui.core import plugin_package
from pycangui.ui.main_window import MainWindow
from pycangui.xcp.a2l import A2l
from PySide6.QtCore import QSettings, Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QComboBox

from a2lgen import a2ltool
from a2lgen.config import Config, Item
from a2lgen.pane import AS, BY_HAND, FACTOR, HIGH, LOW, MISSING, UNIT

ROOT = Path(__file__).resolve().parents[1]
ELF = Path(__file__).parent / "data" / "demo.elf"
PANE = "a2lgen:main"


def wait_for(app, condition, seconds: float = 30.0) -> bool:
    end = time.monotonic() + seconds
    while not condition() and time.monotonic() < end:
        app.processEvents()
        time.sleep(0.01)
    app.processEvents()
    return condition()


@pytest.fixture
def window(app, tmp_path, monkeypatch):
    if not a2ltool.program(ROOT / "a2lgen").is_file():
        pytest.fail("a2ltool is not built: python build/build.py")
    monkeypatch.setenv("PYCANGUI_HOME", str(tmp_path / "home"))
    QSettings().clear()
    win = MainWindow()
    win.show()
    app.processEvents()
    folder = tmp_path / "a2lgen"
    shutil.copytree(ROOT / "a2lgen", folder, ignore=shutil.ignore_patterns("__pycache__"))
    plugin_package.install_folder(folder, win.ctx.workspace_dir / "plugins")
    win._reload_plugins()
    app.processEvents()
    yield win
    win.close()


@pytest.fixture
def view(app, window):
    window.panes.show(PANE)
    return window.panes.view(PANE)


def finished(app, view, doing: str) -> int:
    assert wait_for(app, lambda: not view.run.running)
    assert view.last is not None and view.last[0] == doing
    return view.last[1]


def files(app, view, tmp_path) -> Path:
    """The demo ELF, an A2L and its configuration in a folder of their own, the ELF listed."""
    folder = tmp_path / "ecu"
    folder.mkdir(exist_ok=True)
    out = folder / "demo.a2l"
    view.elf.setText(str(ELF))
    view.a2l.setText(str(out))
    view._a2l_set()
    view._elf_set()
    assert wait_for(app, lambda: not view.lister.running and view.variables)
    return out


def select(view, *names: str) -> None:
    view.tree.clearSelection()
    for name in names:
        row = view.rows.get(name)
        if row is None:  # a structure: its group
            row = next(r.parent() for n, r in view.rows.items() if n.startswith(f"{name}."))
        row.setSelected(True)


def config_of(view) -> Config:
    return Config.read(Path(view.config_path.text()))


def measured(a2l: Path, block: str = "MEASUREMENT") -> set[str]:
    return set(re.findall(rf"/begin {block}\s+(\S+)", a2l.read_text(encoding="utf-8")))


def test_it_installs_with_a_pane(app, window):
    assert window.plugins.errors() == {}
    assert "A2L generator" in [r.label for r in window.plugins.working()]
    assert PANE in window.panes.docks


def test_the_elfs_variables_are_listed_in_a_tree(app, view, tmp_path):
    files(app, view, tmp_path)
    assert {"meas_battery_mv", "meas_motor.speed", "cal_table"} <= set(view.rows)
    speed = view.rows["meas_motor.speed"]
    assert speed.parent() is not None and speed.parent().text(0) == "meas_motor"
    assert view.config_path.text().endswith("demo_a2l.h"), "the configuration beside the A2L"


def test_chosen_variables_are_kept_in_the_configuration(app, view, tmp_path):
    files(app, view, tmp_path)
    select(view, "meas_battery_mv", "meas_motor")  # a structure: its members
    view.choose("MEASURE")
    select(view, "cal_table")
    view.choose("PARAMETER")
    kept = config_of(view).items
    assert {name: item.kind for name, item in kept.items()} == {
        "meas_battery_mv": "MEASURE",
        "meas_motor.speed": "MEASURE",
        "meas_motor.temperature": "MEASURE",
        "meas_motor.torque": "MEASURE",
        "cal_table": "PARAMETER",
    }
    assert kept["meas_battery_mv"].data_type == "UWORD" and kept["cal_table"].data_type == "SWORD"
    assert Path(view.config_path.text()).with_suffix(".args").is_file(), "and the command"
    select(view, "meas_motor")
    view.choose(None)
    assert set(config_of(view).items) == {"meas_battery_mv", "cal_table"}
    assert view.rows["meas_motor.speed"].text(AS) == ""


def test_a_selected_structure_takes_only_the_members_the_filter_shows(app, view, tmp_path):
    files(app, view, tmp_path)
    view.filter.setText("speed|torque")
    assert view.rows["meas_motor.temperature"].isHidden()
    select(view, "meas_motor")
    view.choose("MEASURE")
    assert set(config_of(view).items) == {"meas_motor.speed", "meas_motor.torque"}
    view.filter.setText("")
    view.chosen_only.setChecked(True)
    assert view.rows["meas_battery_mv"].isHidden()
    assert not view.rows["meas_motor.speed"].isHidden()


def test_a_cell_edited_is_kept_and_one_that_is_wrong_is_put_back(app, view, tmp_path):
    files(app, view, tmp_path)
    select(view, "meas_battery_mv")
    view.choose("MEASURE")
    row = view.rows["meas_battery_mv"]
    row.setText(UNIT, "V")
    assert config_of(view).items["meas_battery_mv"].unit == "V"
    row.setText(LOW, "not a number")
    assert row.text(LOW) == "" and config_of(view).items["meas_battery_mv"].low == ""
    assert not view.rows["meas_position"].flags() & Qt.ItemIsEditable, "only a chosen one"


def test_create_makes_the_a2l_from_the_configuration_and_it_checks(app, view, tmp_path):
    out = files(app, view, tmp_path)
    select(view, "meas_battery_mv", "meas_flags")
    view.choose("MEASURE")
    select(view, "cal_speed_limit")
    view.choose("PARAMETER")
    row = view.rows["meas_battery_mv"]
    for column, value in ((FACTOR, "0.001"), (UNIT, "V"), (HIGH, "15")):
        row.setText(column, value)
    assert row.text(LOW) == "0", "the other limit is the type's own"
    row.setText(LOW, "1")
    kept = config_of(view).items["meas_battery_mv"]
    assert (kept.low, kept.high) == ("1", "15")
    view.create()
    assert not view.create_button.isEnabled() and view.stop_button.isEnabled()
    assert finished(app, view, "create") == 0, view.output.toPlainText()
    assert measured(out) == {"meas_battery_mv", "meas_flags"}
    assert measured(out, "CHARACTERISTIC") == {"cal_speed_limit"}
    text = out.read_text(encoding="utf-8")
    assert re.search(r"COEFFS_LINEAR 0.001 0", text) and re.search(r"MATRIX_DIM 4", text)
    view.check()
    assert finished(app, view, "check") == 0


def test_the_command_copied_is_the_one_create_runs(app, view, tmp_path):
    files(app, view, tmp_path)
    select(view, "meas_battery_mv")
    view.choose("MEASURE")
    view.copy_command()
    copied = QGuiApplication.clipboard().text()
    assert "@demo_a2l.args" in copied and str(tmp_path / "ecu") in copied


def test_create_asks_before_replacing_an_a2l(app, view, tmp_path, monkeypatch):
    out = files(app, view, tmp_path)
    select(view, "meas_battery_mv")
    view.choose("MEASURE")
    out.write_text("mine", encoding="utf-8")
    monkeypatch.setattr(view, "may_overwrite", lambda _path: False)
    view.create()
    assert not view.run.running and out.read_text(encoding="utf-8") == "mine"
    monkeypatch.setattr(view, "may_overwrite", lambda _path: True)
    view.create()
    assert finished(app, view, "create") == 0 and "meas_battery_mv" in measured(out)


BASE = Path(__file__).parent / "data" / "base.a2l"


def test_create_starts_from_the_base_a2l_and_only_reads_it(app, view, tmp_path):
    out = files(app, view, tmp_path)
    base = out.with_name("base.a2l")
    shutil.copy(BASE, base)
    view.base.setText(str(base))
    view._keep()
    select(view, "meas_battery_mv")
    view.choose("MEASURE")
    view.create()
    assert finished(app, view, "create") == 0, view.output.toPlainText()
    text = out.read_text(encoding="utf-8")
    assert "/begin MEMORY_SEGMENT CAL" in text and "/begin XCP_ON_CAN" in text
    assert measured(out) == {"meas_battery_mv"}
    assert base.read_bytes() == BASE.read_bytes()


def test_a_base_a2l_that_is_not_there_or_is_the_a2l_itself_stops_create(app, view, tmp_path):
    out = files(app, view, tmp_path)
    select(view, "meas_battery_mv")
    view.choose("MEASURE")
    for base in (tmp_path / "missing.a2l", out):
        if base == out:
            shutil.copy(BASE, out)
        view.base.setText(str(base))
        view.create()
        assert not view.run.running and view.last is None
    assert out.read_bytes() == BASE.read_bytes(), "the base, chosen as the A2L, is left alone"


def test_nothing_runs_without_an_elf_or_a_choice_of_variables(app, view, tmp_path):
    files(app, view, tmp_path)
    view.create()
    assert not view.run.running and view.last is None
    select(view, "meas_battery_mv")
    view.choose("MEASURE")
    view.elf.setText(str(tmp_path / "missing.elf"))
    view.create()
    assert not view.run.running and view.last is None


def test_what_the_elf_lacks_and_what_is_written_by_hand_are_shown(app, view, tmp_path):
    folder = tmp_path / "ecu"
    folder.mkdir()
    config = Config(
        "/*\n@@ SYMBOL = meas_position\n@@ A2L_TYPE = MEASURE\n@@ DATA_TYPE = SLONG\n"
        '@@ CONVERSION = FORMULA "x*2" "mm"\n@@ END\n*/\n'
    )
    config.set(Item("gone_from_the_build", "MEASURE", "UBYTE"))
    config.write(folder / "demo_a2l.h")
    files(app, view, tmp_path)
    assert view.rows["gone_from_the_build"].parent().text(0) == MISSING
    assert view.rows["meas_position"].text(AS) == BY_HAND
    select(view, "meas_position")
    view.choose(None)
    assert "meas_position" in config_of(view).by_hand, "left to whoever wrote it"


def test_update_after_create(app, view, tmp_path):
    out = files(app, view, tmp_path)
    select(view, "meas_battery_mv", "meas_position")
    view.choose("MEASURE")
    view.create()
    assert finished(app, view, "create") == 0
    before = measured(out)
    view.update_a2l()
    assert finished(app, view, "update") == 0
    assert measured(out) == before


def test_a_failed_check_is_told_with_its_exit_code(app, view, tmp_path):
    broken = tmp_path / "broken.a2l"
    broken.write_text('ASAP2_VERSION 1 71\n/begin PROJECT p ""\n', encoding="utf-8")
    view.a2l.setText(str(broken))
    view.check()
    assert finished(app, view, "check") != 0
    assert view.output.toPlainText(), "what a2ltool said is shown"


def test_the_files_are_kept_in_the_workspace(app, window, view, tmp_path):
    files(app, view, tmp_path)
    view.base.setText(str(BASE))
    view._keep()
    select(view, "meas_battery_mv")
    view.choose("MEASURE")
    window.plugins.unload("a2lgen")
    window._reload_plugins()
    app.processEvents()
    window.panes.show(PANE)
    again = window.panes.view(PANE)
    assert again.elf.text() == str(ELF) and again.config_path.text() == view.config_path.text()
    assert again.base.text() == str(BASE)
    assert wait_for(app, lambda: not again.lister.running and again.variables)
    assert again.rows["meas_battery_mv"].text(AS) == "Measurement"


def test_its_files_are_chosen_in_pycanguis_dialogs(app, view, tmp_path, monkeypatch):
    """Where pycangui offers them (plugin API 4), which remember each kind of
    file's folder; an A2L is never asked about twice."""
    asked = []

    def save_file(caption, filter, start, kind, confirm_overwrite=True, parent=None):
        asked.append((kind, start, confirm_overwrite))
        return str(tmp_path / "chosen.a2l")

    def open_file(caption, filter, start, kind, parent=None):
        asked.append((kind, start, None))
        return str(tmp_path / "chosen.elf")

    monkeypatch.setattr(view.app, "save_file", save_file)
    monkeypatch.setattr(view.app, "open_file", open_file)
    view.a2l.setText(str(tmp_path / "before.a2l"))
    view._choose_a2l()
    view._choose_elf()
    assert asked[0] == ("a2l", str(tmp_path / "before.a2l"), False)
    assert asked[1][0] == "elf"
    assert view.a2l.text() == str(tmp_path / "chosen.a2l")
    assert view.elf.text() == str(tmp_path / "chosen.elf")


def test_replacing_an_a2l_is_asked_in_pycanguis_box(app, view, tmp_path, monkeypatch):
    questions = []
    monkeypatch.setattr(
        view.app, "ask", lambda title, text, parent: questions.append(title) or True
    )
    assert view.may_overwrite(tmp_path / "out.a2l")
    assert len(questions) == 1


# --- the memory segments --------------------------------------------------------------------
def sections_offered(view) -> dict[str, object]:
    """The From ELF menu's actions, by section name."""
    view._fill_sections(view.sections_menu, view.add_section)
    return {a.text().split("\t")[0]: a for a in view.sections_menu.actions() if a.isEnabled()}


def shown(view) -> list[tuple]:
    """The table, row by row: name, kind, memory, address, size, pages."""
    table = view.segments
    return [
        (table.item(row, 0).text(), table.cellWidget(row, 1).currentText(),
         table.cellWidget(row, 2).currentText(), *(table.item(row, c).text() for c in (3, 4, 5)))
        for row in range(table.rowCount())
    ]  # fmt: skip


def test_segments_from_the_elf_go_into_a_base_beside_the_a2l_and_through_create(
    app, view, tmp_path
):
    out = files(app, view, tmp_path)
    offered = sections_offered(view)
    assert ".text" in offered and ".data" in offered and ".debug_info" not in offered
    offered[".text"].trigger()
    offered[".data"].trigger()
    base = out.with_name("demo_base.a2l")
    assert view.base.text() == str(base) and base.is_file()
    rows = shown(view)
    assert [r[:3] for r in rows] == [("text", "CODE", "FLASH"), ("data", "VARIABLES", "RAM")]
    # The data section made a calibration segment in flash, with two pages.
    view.segments.cellWidget(1, 1).setCurrentText("DATA")
    view.segments.cellWidget(1, 2).setCurrentText("FLASH")
    view.segments.item(1, 5).setText("2")
    assert shown(view)[1][1:3] == ("DATA", "FLASH") and shown(view)[1][5] == "2"
    select(view, "meas_battery_mv")
    view.choose("MEASURE")
    assert "demo_base.a2l" in Path(view.config_path.text()).with_suffix(".args").read_text()
    view.create()
    assert finished(app, view, "create") == 0, view.output.toPlainText()
    read = A2l.load(str(out))
    assert [s.name for s in read.memory_segments] == ["text", "data"]
    assert [(p.segment_name, p.number, p.writable) for p in read.pages["XCP"]] == [
        ("data", 0, False),
        ("data", 1, True),
    ]


def test_a_wrong_cell_is_put_back_and_the_base_is_left_as_it_was(app, view, tmp_path):
    out = files(app, view, tmp_path)
    view.add_segment()
    view.add_segment()
    base = out.with_name("demo_base.a2l")
    before, rows = base.read_bytes(), shown(view)
    for row, column, text in ((0, 4, "big"), (0, 4, "0"), (0, 5, "256"), (1, 0, rows[0][0]),
                              (0, 0, "2nd"), (0, 3, "0xFFFFFFFF")):  # fmt: skip
        view.segments.item(row, column).setText(text)
        assert base.read_bytes() == before and shown(view) == rows, (row, column, text)
    view.segments.item(0, 3).setText("4096")
    view.segments.cellWidget(1, 2).setCurrentText("RAM")
    assert shown(view)[0][3] == "0x1000", "taken as decimal, shown as hex"
    assert shown(view)[1][2] == "RAM"
    # The cells are set, not made again: no boxes left over the table.
    assert len(view.segments.findChildren(QComboBox)) == 2 * len(rows)


def test_segments_written_by_hand_and_the_rest_of_the_base_are_kept(app, view, tmp_path):
    out = files(app, view, tmp_path)
    base = out.with_name("base.a2l")
    shutil.copy(BASE, base)
    view.base.setText(str(base))
    view._base_set()
    assert shown(view) == [] and view.by_hand_segments.text(), "CAL, which has a checksum"
    view.add_segment()
    assert len(shown(view)) == 1
    assert "/begin CHECKSUM XCP_ADD_11" in base.read_text(encoding="utf-8")
    view.segments.selectRow(0)
    view.remove_segments()
    assert shown(view) == [] and base.read_bytes() == BASE.read_bytes()


def test_without_an_a2l_or_a_base_no_segment_is_written(app, view, tmp_path):
    view.add_segment()
    assert shown(view) == [] and view.base.text() == ""
    assert sections_offered(view) == {}


# --- variables by section or range ----------------------------------------------------------
def add_rule(view, menu, section: str) -> None:
    add = view.add_section_rule if menu == "section" else view.add_range_rule
    menu = view.rule_sections_menu if menu == "section" else view.rule_ranges_menu
    view._fill_sections(menu, add)
    next(a for a in menu.actions() if a.text().split("\t")[0] == section).trigger()


def in_section(view, section: str) -> set[str]:
    bounds = next((s.address, s.address + s.size) for s in view.sections if s.name == section)
    return {n for n, v in view.variables.items() if bounds[0] <= v.address < bounds[1]}


def test_variables_taken_by_section_and_range_go_through_create(app, view, tmp_path):
    out = files(app, view, tmp_path)
    add_rule(view, "section", ".bss")
    bss = in_section(view, ".bss")
    assert bss and all(view.picked(name) == "MEASURE" for name in bss)
    assert view.rules_table.item(0, 4).text() == str(len(bss))
    # A range over .data, made characteristics and narrowed to one variable,
    # the end first: it must stay after the start.
    add_rule(view, "range", ".data")
    view.rules_table.cellWidget(1, 0).setCurrentIndex(1)
    start = view.variables["cal_speed_limit"].address
    view.rules_table.item(1, 3).setText(hex(start + 2))
    view.rules_table.item(1, 2).setText(hex(start))
    assert [r.kind for r in config_of(view).rules] == ["MEASURE", "PARAMETER"]
    assert (config_of(view).rules[1].start, config_of(view).rules[1].end) == (start, start + 2)
    assert view.picked("cal_speed_limit") == "PARAMETER" and view.picked("cal_gain") is None
    view.chosen_only.setChecked(True)
    assert not view.rows["meas_position"].isHidden() and view.rows["cal_gain"].isHidden()
    view.create()
    assert finished(app, view, "create") == 0, view.output.toPlainText()
    assert measured(out, "CHARACTERISTIC") == {"cal_speed_limit"}
    assert bss <= measured(out)
    view.rules_table.selectRow(0)
    view.remove_rules()
    assert [r.kind for r in config_of(view).rules] == ["PARAMETER"]
    assert view.picked("meas_position") is None


def test_a_variable_chosen_as_the_other_kind_from_its_rule_is_warned_of(app, view, tmp_path):
    files(app, view, tmp_path)
    select(view, "cal_speed_limit")
    view.choose("MEASURE")
    assert view.clashes() == [] and view.rules_note.text() == ""
    add_rule(view, "section", ".data")
    view.rules_table.cellWidget(0, 0).setCurrentIndex(1)
    assert view.clashes() == ["cal_speed_limit"] and view.rules_note.text()
    view.rules_table.cellWidget(0, 0).setCurrentIndex(0)
    assert view.clashes() == []


def test_a_wrong_rule_is_put_back_and_the_configuration_left_as_it_was(app, view, tmp_path):
    files(app, view, tmp_path)
    add_rule(view, "range", ".data")
    add_rule(view, "section", ".bss")
    path = Path(view.config_path.text())
    before = path.read_bytes()
    for row, column, text in ((0, 3, "0x0"), (0, 2, "start"), (1, 1, ". bss"), (1, 1, "")):
        view.rules_table.item(row, column).setText(text)
        assert path.read_bytes() == before, (row, column, text)
    assert len(view.rules_table.findChildren(QComboBox)) == 2


def test_rules_written_by_hand_are_left_alone(app, view, tmp_path):
    files(app, view, tmp_path)
    path = Path(view.config_path.text())
    path.write_text("/* a2lgen rules: by hand\nMEASUREMENT_SECTION .bss\nmore\n*/\n")
    view.load_config()
    assert view.config.rules_by_hand and view.rules_note.text()
    add_rule(view, "section", ".data")
    assert path.read_text() == "/* a2lgen rules: by hand\nMEASUREMENT_SECTION .bss\nmore\n*/\n"
