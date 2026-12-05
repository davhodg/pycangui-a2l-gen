# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 davhodg
"""The A2L generator pane: the ELF's variables, which go into the A2L and how, and a2ltool.

The ELF's variables are listed in a tree -- a structure's members under it --
read by a2ltool itself, so the names are the ones it takes. Each can be made a
measurement or a characteristic, with a conversion (factor and offset), a unit,
limits and a description, edited in place.

What is chosen is kept in the configuration, a file of a2ltool's own source
comments (see config.py), with a response file beside it holding the whole
command. Create runs that response file, as a build would, so the A2L can be
made the same way with no pycangui: ``a2ltool @name_a2l.args`` in its folder.

An optional base A2L holds what a2ltool cannot make -- the XCP block, memory
segments and pages -- and Create starts from it rather than from nothing. Create
only reads it. The memory segments are edited on the Memory tab, which writes
them into the base A2L and leaves the rest of it as it was (see memory.py).

Variables can also be taken by the section they are in, or by an address range,
on the By section or range tab: rules kept in the configuration and passed to
a2ltool in the response file. The tree marks the variables they take.
"""

from __future__ import annotations

import re
import tempfile
from dataclasses import replace
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from . import config as cfg
from . import memory as mem
from .a2ltool import (
    UPDATE_TYPES,
    Run,
    Variable,
    check_args,
    listing_args,
    read_listing,
    update_args,
    write_response,
)

ELF_FILTER = "ELF files (*.elf *.out *.axf *.abs *.exe);;All files (*)"
A2L_FILTER = "A2L files (*.a2l);;All files (*)"
CONFIG_FILTER = "a2ltool source comments (*.h *.c *.txt);;All files (*)"
#: What each field is kept under in the plugin's settings.
KEPT = ("elf", "a2l", "config", "base")

#: The tree's columns.
COLUMNS = ("Name", "As", "Type", "Factor", "Offset", "Unit", "Minimum", "Maximum", "Description")
NAME, AS, TYPE, FACTOR, OFFSET, UNIT, LOW, HIGH, DESCRIPTION = range(len(COLUMNS))
#: The columns edited in place, and the Item field each one is.
EDITED = {FACTOR: "factor", OFFSET: "offset", UNIT: "unit", LOW: "low", HIGH: "high",
          DESCRIPTION: "description"}  # fmt: skip
#: How each kind is shown.
SHOWN = {"MEASURE": "Measurement", "PARAMETER": "Characteristic"}
BY_HAND = "By hand"
#: The group for variables in the configuration that the ELF does not have.
MISSING = "Not in the ELF"

#: The memory table's columns.
SEGMENT_COLUMNS = ("Name", "Kind", "Memory", "Address", "Size", "Pages", "Description")
S_NAME, S_KIND, S_MEMORY, S_ADDRESS, S_SIZE, S_PAGES, S_DESCRIPTION = range(len(SEGMENT_COLUMNS))
#: The size a segment added by hand starts with.
NEW_SIZE = 0x1000

#: The rules table's columns.
RULE_COLUMNS = ("As", "Section", "Start", "End", "Variables")
R_AS, R_SECTION, R_START, R_END, R_COUNT = range(len(RULE_COLUMNS))


def default_config(a2l: Path) -> Path:
    """Where the configuration goes if nobody said: beside the A2L, ``x.a2l`` -> ``x_a2l.h``."""
    return a2l.with_name(f"{a2l.stem}_a2l.h")


def default_base(a2l: Path) -> Path:
    """Where the base A2L goes if nobody said: beside the A2L, ``x.a2l`` -> ``x_base.a2l``."""
    return a2l.with_name(f"{a2l.stem}_base.a2l")


def matcher(text: str):
    """A test of a name against the filter: a regular expression, any case; or
    the text itself if it is not one."""
    try:
        pattern = re.compile(text, re.IGNORECASE)
    except re.error:
        lowered = text.lower()
        return lambda name: lowered in name.lower()
    return lambda name: pattern.search(name) is not None


class A2lGenView(QWidget):
    def __init__(self, app, folder: Path) -> None:
        super().__init__()
        self.app = app
        find = getattr(app, "program", None)  # plugin API 4
        self.run = Run(folder, self, find)
        self.run.finished.connect(self._done)
        self.lister = Run(folder, self, find)
        self.lister.finished.connect(self._listed)
        #: What the last run was, and what it ended with; None before the first.
        self.last: tuple[str, int] | None = None
        self._doing = ""
        #: The ELF's variables by name, as a2ltool listed them.
        self.variables: dict[str, Variable] = {}
        self.config = cfg.Config()
        #: The tree's row for each variable, by name.
        self.rows: dict[str, QTreeWidgetItem] = {}
        self._listing: Path | None = None
        self._wanted: Path | None = None
        self._scratch: tempfile.TemporaryDirectory | None = None
        self._filling = False
        #: The base A2L as read, with its segments; None where there is no file yet.
        self.memory: mem.Base | None = None
        #: The ELF's loaded sections, as read with its variables.
        self.sections: list[mem.Section] = []

        self.elf = QLineEdit()
        self.elf.setToolTip("The program built for the ECU, with its debug information (DWARF).")
        self.a2l = QLineEdit()
        self.a2l.setToolTip("The A2L file: written by Create, updated by Update, read by Check.")
        self.base = QLineEdit()
        self.base.setPlaceholderText("optional")
        self.base.setToolTip(
            "An A2L to start from, holding what a2ltool cannot make: the XCP block,\n"
            "memory segments and pages. Create adds the variables to it and writes\n"
            "the A2L above, and only reads this file. The Memory tab writes its segments."
        )
        self.config_path = QLineEdit()
        self.config_path.setToolTip(
            "Which variables go into the A2L and how, kept as a2ltool's source comments,\n"
            "with the command beside it (.args): a build makes the same A2L with\n"
            "a2ltool @<name>.args, run in this file's folder."
        )
        browse = []
        choosers = (self._choose_elf, self._choose_a2l, self._choose_base, self._choose_config)
        for chooser in choosers:
            button = QPushButton("Browse...")
            button.clicked.connect(chooser)
            browse.append(button)

        self.filter = QLineEdit()
        self.filter.setPlaceholderText("Filter: a regular expression on the name")
        self.filter.textChanged.connect(self._apply_filter)
        self.chosen_only = QCheckBox("Chosen only")
        self.chosen_only.toggled.connect(self._apply_filter)
        self.read_button = app.with_icon(QPushButton("Read ELF"), "read")
        self.read_button.setToolTip("List the ELF's variables again, after a rebuild.")
        self.read_button.clicked.connect(self.list_variables)
        self.measure_button = QPushButton("Measurement")
        self.measure_button.setToolTip("Make the selected variables measurements, read as it runs.")
        self.measure_button.clicked.connect(lambda: self.choose("MEASURE"))
        self.parameter_button = QPushButton("Characteristic")
        self.parameter_button.setToolTip("Make the selected variables characteristics, calibrated.")
        self.parameter_button.clicked.connect(lambda: self.choose("PARAMETER"))
        self.leave_button = QPushButton("Leave out")
        self.leave_button.setToolTip("Take the selected variables out of the A2L.")
        self.leave_button.clicked.connect(lambda: self.choose(None))
        self.count = QLabel()

        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(COLUMNS)
        self.tree.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.tree.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.tree.setAlternatingRowColors(True)
        self.tree.setUniformRowHeights(True)
        self.tree.itemDoubleClicked.connect(self._edit)
        self.tree.itemChanged.connect(self._changed)
        self.tree.header().resizeSection(NAME, 220)
        self.tree.header().resizeSection(AS, 170)
        self.tree.setToolTip(
            "Double-click a chosen variable's factor, offset, unit, limits or description\n"
            "to change it. Limits are physical: in the unit, after the conversion."
        )

        self.segments = QTableWidget(0, len(SEGMENT_COLUMNS))
        self.segments.setHorizontalHeaderLabels(SEGMENT_COLUMNS)
        self.segments.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.segments.setAlternatingRowColors(True)
        self.segments.verticalHeader().setVisible(False)
        self.segments.horizontalHeader().setStretchLastSection(True)
        for column, width in ((S_NAME, 120), (S_KIND, 170), (S_ADDRESS, 90), (S_SIZE, 90),
                              (S_PAGES, 50)):  # fmt: skip
            self.segments.horizontalHeader().resizeSection(column, width)
        self.segments.itemChanged.connect(self._segment_edited)
        self.segments.setToolTip(
            "The ECU's memory segments, written into the base A2L as you change them.\n"
            "Pages: calibration pages, 0 for none. Page 0 is the reference page, which\n"
            "the master may not write; the others are working pages."
        )
        self.add_segment_button = QPushButton("Add")
        self.add_segment_button.setToolTip("Add a segment, to be filled in.")
        self.add_segment_button.clicked.connect(self.add_segment)
        self.from_elf_button = QPushButton("From ELF")
        self.from_elf_button.setToolTip("Add a segment over one of the ELF's sections.")
        self.sections_menu = QMenu(self)
        self.sections_menu.aboutToShow.connect(
            lambda: self._fill_sections(self.sections_menu, self.add_section)
        )
        self.from_elf_button.setMenu(self.sections_menu)
        self.remove_segment_button = QPushButton("Remove")
        self.remove_segment_button.setToolTip("Take the selected segments out of the base A2L.")
        self.remove_segment_button.clicked.connect(self.remove_segments)
        self.by_hand_segments = QLabel()
        self.by_hand_segments.setWordWrap(True)

        self.rules_table = QTableWidget(0, len(RULE_COLUMNS))
        self.rules_table.setHorizontalHeaderLabels(RULE_COLUMNS)
        self.rules_table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.rules_table.setAlternatingRowColors(True)
        self.rules_table.verticalHeader().setVisible(False)
        self.rules_table.horizontalHeader().setStretchLastSection(True)
        for column, width in ((R_AS, 130), (R_SECTION, 160), (R_START, 110), (R_END, 110)):
            self.rules_table.horizontalHeader().resizeSection(column, width)
        self.rules_table.itemChanged.connect(self._rule_edited)
        self.rules_table.setToolTip(
            "Variables a2ltool takes as measurements or characteristics: all those in a\n"
            "section, or those that start in a range, up to but not including its end.\n"
            "A variable chosen on the Variables tab keeps what it says there."
        )
        self.by_section_button = QPushButton("Section")
        self.by_section_button.setToolTip("Take the variables in one of the ELF's sections.")
        self.rule_sections_menu = QMenu(self)
        self.rule_sections_menu.aboutToShow.connect(
            lambda: self._fill_sections(self.rule_sections_menu, self.add_section_rule)
        )
        self.by_section_button.setMenu(self.rule_sections_menu)
        self.by_range_button = QPushButton("Range")
        self.by_range_button.setToolTip(
            "Take the variables in an address range, starting from a section's, to narrow."
        )
        self.rule_ranges_menu = QMenu(self)
        self.rule_ranges_menu.aboutToShow.connect(
            lambda: self._fill_sections(self.rule_ranges_menu, self.add_range_rule)
        )
        self.by_range_button.setMenu(self.rule_ranges_menu)
        self.remove_rule_button = QPushButton("Remove")
        self.remove_rule_button.setToolTip("Take the selected rules out.")
        self.remove_rule_button.clicked.connect(self.remove_rules)
        self.rules_note = QLabel()
        self.rules_note.setWordWrap(True)

        self.update_kind = QComboBox()
        for kind in UPDATE_TYPES:
            self.update_kind.addItem(kind.capitalize(), kind)
        self.update_kind.setToolTip(
            "Full: addresses, types and limits from the rebuilt ELF. Addresses: only those."
        )
        self.strict = QCheckBox("Strict")
        self.strict.setChecked(True)
        self.strict.setToolTip(
            "Anything inconsistent at all is an error, not only what breaks the file."
        )
        self.create_button = app.with_icon(QPushButton("Create"), "write")
        self.create_button.setToolTip(
            "Write a new A2L from the ELF and the configuration, as a2ltool @<name>.args does."
        )
        self.create_button.clicked.connect(self.create)
        self.update_button = app.with_icon(QPushButton("Update"), "switch")
        self.update_button.setToolTip("Bring the A2L up to date with the ELF after a rebuild.")
        self.update_button.clicked.connect(self.update_a2l)
        self.check_button = app.with_icon(QPushButton("Check"), "read")
        self.check_button.setToolTip("Check the A2L.")
        self.check_button.clicked.connect(self.check)
        self.command_button = QPushButton("Copy command")
        self.command_button.setToolTip(
            "Copy the command that makes the A2L without pycangui, for a build or a release."
        )
        self.command_button.clicked.connect(self.copy_command)
        self.stop_button = app.with_icon(QPushButton("Stop"), "stop")
        self.stop_button.clicked.connect(self.run.stop)
        self.status = QLabel()
        self.status.setWordWrap(True)
        self.output = QPlainTextEdit()
        self.output.setReadOnly(True)
        self.output.setFont(app.mono_font())
        self.output.setLineWrapMode(QPlainTextEdit.NoWrap)

        files = QGridLayout()
        for row, (label, box) in enumerate(
            (
                ("ELF", self.elf),
                ("A2L", self.a2l),
                ("Base A2L", self.base),
                ("Configuration", self.config_path),
            )
        ):
            files.addWidget(QLabel(label), row, 0)
            files.addWidget(box, row, 1)
            files.addWidget(browse[row], row, 2)

        picking = QHBoxLayout()
        picking.addWidget(self.filter, 1)
        picking.addWidget(self.chosen_only)
        picking.addWidget(self.read_button)
        kinds = QHBoxLayout()
        for button in (self.measure_button, self.parameter_button, self.leave_button):
            kinds.addWidget(button)
        kinds.addStretch(1)
        kinds.addWidget(self.count)
        variables = QWidget()
        column = QVBoxLayout(variables)
        column.setContentsMargins(0, 0, 0, 0)
        column.addLayout(picking)
        column.addLayout(kinds)
        column.addWidget(self.tree, 1)

        buttons = QHBoxLayout()
        buttons.addWidget(self.create_button)
        buttons.addWidget(self.update_button)
        buttons.addWidget(self.update_kind)
        buttons.addWidget(self.check_button)
        buttons.addWidget(self.strict)
        buttons.addWidget(self.command_button)
        buttons.addStretch(1)
        buttons.addWidget(self.stop_button)
        results = QWidget()
        below = QVBoxLayout(results)
        below.setContentsMargins(0, 0, 0, 0)
        below.addLayout(buttons)
        below.addWidget(self.status)
        below.addWidget(self.output, 1)

        memory = QWidget()
        rows = QVBoxLayout(memory)
        rows.setContentsMargins(0, 0, 0, 0)
        segment_buttons = QHBoxLayout()
        for button in (self.add_segment_button, self.from_elf_button, self.remove_segment_button):
            segment_buttons.addWidget(button)
        segment_buttons.addStretch(1)
        rows.addLayout(segment_buttons)
        rows.addWidget(self.segments, 1)
        rows.addWidget(self.by_hand_segments)

        by_rule = QWidget()
        rule_rows = QVBoxLayout(by_rule)
        rule_rows.setContentsMargins(0, 0, 0, 0)
        rule_buttons = QHBoxLayout()
        for button in (self.by_section_button, self.by_range_button, self.remove_rule_button):
            rule_buttons.addWidget(button)
        rule_buttons.addStretch(1)
        rule_rows.addLayout(rule_buttons)
        rule_rows.addWidget(self.rules_table, 1)
        rule_rows.addWidget(self.rules_note)

        self.tabs = QTabWidget()
        self.tabs.addTab(variables, "Variables")
        self.tabs.addTab(by_rule, "By section or range")
        self.tabs.addTab(memory, "Memory")

        split = QSplitter(Qt.Vertical)
        split.addWidget(self.tabs)
        split.addWidget(results)
        split.setStretchFactor(0, 3)
        split.setStretchFactor(1, 1)

        layout = QVBoxLayout(self)
        layout.addLayout(files)
        layout.addWidget(split, 1)

        self._restore()
        self.elf.editingFinished.connect(self._elf_set)
        self.a2l.editingFinished.connect(self._a2l_set)
        self.base.editingFinished.connect(self._base_set)
        self.config_path.editingFinished.connect(self._config_set)
        self._enable()

    # --- what it was left with -----------------------------------------------------------
    def _restore(self) -> None:
        settings = self.app.settings
        self.elf.setText(settings.get("elf", ""))
        self.a2l.setText(settings.get("a2l", ""))
        self.base.setText(settings.get("base", ""))
        self.config_path.setText(settings.get("config", ""))
        self.load_config()
        self.load_base()
        self.list_variables()

    def _keep(self) -> None:
        settings = self.app.settings
        settings.set("elf", self.elf.text().strip())
        settings.set("a2l", self.a2l.text().strip())
        settings.set("base", self.base.text().strip())
        settings.set("config", self.config_path.text().strip())

    def _path(self, box: QLineEdit) -> Path | None:
        text = box.text().strip()
        return Path(text) if text else None

    def _elf_set(self) -> None:
        self._keep()
        self.list_variables()

    def _a2l_set(self) -> None:
        a2l = self._path(self.a2l)
        if a2l is not None and self._path(self.config_path) is None:
            self.config_path.setText(str(default_config(a2l)))
            self.load_config()
        self._keep()

    def _base_set(self) -> None:
        self._keep()
        self.load_base()

    def _config_set(self) -> None:
        self._keep()
        self.load_config()

    def _pick(self, kind: str, caption: str, start: str, filter: str, save: bool) -> str:
        """A file chosen, or "": through pycangui's dialogs where it has them
        (plugin API 4), which remember each kind's folder; Qt's otherwise.

        Saving never asks about replacing a file here: Create asks in its own
        words, and Update and the configuration write over theirs on purpose.
        """
        if hasattr(self.app, "open_file"):
            if save:
                return self.app.save_file(
                    caption, filter, start, kind, confirm_overwrite=False, parent=self
                )
            return self.app.open_file(caption, filter, start, kind, parent=self)
        if save:
            path, _ = QFileDialog.getSaveFileName(
                self, caption, start, filter, options=QFileDialog.DontConfirmOverwrite
            )
        else:
            path, _ = QFileDialog.getOpenFileName(self, caption, start, filter)
        return path

    def _choose_elf(self) -> None:
        path = self._pick("elf", "ELF file", self.elf.text(), ELF_FILTER, save=False)
        if path:
            self.elf.setText(path)
            self._elf_set()

    def _choose_a2l(self) -> None:
        path = self._pick("a2l", "A2L file", self.a2l.text(), A2L_FILTER, save=True)
        if path:
            self.a2l.setText(path)
            self._a2l_set()

    def _choose_base(self) -> None:
        path = self._pick("a2l", "Base A2L", self.base.text(), A2L_FILTER, save=False)
        if path:
            self.base.setText(path)
            self._base_set()

    def _choose_config(self) -> None:
        path = self._pick(
            "config", "Configuration", self.config_path.text(), CONFIG_FILTER, save=True
        )
        if path:
            self.config_path.setText(path)
            self._config_set()

    # --- the configuration ---------------------------------------------------------------
    def load_config(self) -> None:
        path = self._path(self.config_path)
        try:
            if path is None:
                self.config = cfg.Config()
            elif path.is_file():
                self.config = cfg.Config.read(path)
            else:
                self.config = cfg.Config(cfg.header(path))
        except (OSError, UnicodeDecodeError) as error:
            self.config = cfg.Config()
            self.status.setText(f"The configuration could not be read: {error}")
        self.fill()

    def save(self) -> bool:
        """The configuration written, with the command beside it if the ELF and A2L are known."""
        path = self._path(self.config_path)
        if path is None:
            self.status.setText("Choose where the configuration is kept.")
            return False
        try:
            self.config.write(path)
            elf, a2l = self._path(self.elf), self._path(self.a2l)
            if elf is not None and a2l is not None:
                command = cfg.command(path, elf, a2l, self._path(self.base), self.config.rules)
                write_response(command, cfg.args_path(path))
        except OSError as error:
            self.status.setText(f"The configuration could not be written: {error}")
            return False
        return True

    def choose(self, kind: str | None) -> None:
        """The selected variables, and those under a selected structure that the
        filter shows, made measurements or characteristics, or left out."""
        names = self._selected_names()
        if not names:
            self.status.setText("Select the variables first.")
            return
        skipped = 0
        for name in names:
            if name in self.config.by_hand:
                skipped += 1
            elif kind is None:
                self.config.remove(name)
            elif (item := self.config.items.get(name)) is not None:
                self.config.set(replace(item, kind=kind))
            elif (variable := self.variables.get(name)) is not None:
                data_type = cfg.FROM_A2L.get(variable.data_type)
                if data_type is None:
                    skipped += 1
                    continue
                self.config.set(cfg.Item(name, kind, data_type, bitmask=variable.bitmask))
        if self.save():
            self.status.setText(
                f"{skipped} left as they were: written by hand, or a type the format does not have."
                if skipped
                else ""
            )
        for name in names:
            self._show(name)
        self._apply_filter()
        self._count()

    def _selected_names(self) -> list[str]:
        out: list[str] = []
        stack = list(self.tree.selectedItems())
        while stack:
            row = stack.pop()
            name = row.data(NAME, Qt.UserRole)
            if name is not None and name not in out:
                out.append(name)
            stack += [row.child(i) for i in range(row.childCount()) if not row.child(i).isHidden()]
        return out

    # --- the memory segments -------------------------------------------------------------
    def load_base(self) -> None:
        path = self._path(self.base)
        self.memory = None
        if path is not None and path.is_file():
            try:
                self.memory = mem.Base.read(path)
            except (OSError, UnicodeDecodeError) as error:
                self.status.setText(f"The base A2L could not be read: {error}")
        self.fill_segments()

    def fill_segments(self) -> None:
        """The table made to show the segments. Its cells are kept and set, not
        made again: this runs from their own signals."""
        self._filling, was = True, self._filling
        segments = self.memory.segments if self.memory else []
        self.segments.setRowCount(len(segments))
        for row, segment in enumerate(segments):
            cells = {
                S_NAME: segment.name,
                S_ADDRESS: f"0x{segment.address:X}",
                S_SIZE: f"0x{segment.size:X}",
                S_PAGES: str(segment.pages),
                S_DESCRIPTION: segment.description,
            }
            for column, text in cells.items():
                if (item := self.segments.item(row, column)) is None:
                    self.segments.setItem(row, column, QTableWidgetItem(text))
                else:
                    item.setText(text)
            for column, choices, chosen in (
                (S_KIND, mem.KINDS, segment.kind),
                (S_MEMORY, mem.MEMORIES, segment.memory),
            ):
                box = self.segments.cellWidget(row, column)
                if box is None:
                    box = QComboBox()
                    box.addItems(choices)
                    box.currentTextChanged.connect(lambda _t, box=box: self._segment_chosen(box))
                    self.segments.setCellWidget(row, column, box)
                box.setCurrentText(chosen)
        by_hand = self.memory.by_hand if self.memory else []
        self.by_hand_segments.setText(
            "Written by hand, and kept as they are: " + ", ".join(by_hand) if by_hand else ""
        )
        self._filling = was

    def _base_to_change(self) -> tuple[mem.Base, Path] | None:
        """The base A2L the segments go into, and where: a new one beside the A2L
        if none was chosen."""
        path = self._path(self.base)
        if path is None:
            a2l = self._path(self.a2l)
            if a2l is None:
                self.status.setText("Choose the A2L file, or the base A2L, first.")
                return None
            path = default_base(a2l)
            self.base.setText(str(path))
            self._keep()
            if path.is_file():
                self.load_base()
        if self.memory is None:
            if path.is_file():
                self.status.setText(f"The base A2L, {path.name}, could not be read.")
                return None
            a2l = self._path(self.a2l)
            self.memory = mem.Base.empty((a2l or path).stem)
        if not self.memory.readable:
            self.status.setText(f"{path.name} has no PROJECT and MODULE to put segments in.")
            return None
        return self.memory, path

    def write_segments(self, segments: list[mem.Segment]) -> bool:
        """The segments checked and written into the base A2L; the table shows
        what is there afterwards."""
        if (found := self._base_to_change()) is None:
            self.fill_segments()
            return False
        base, path = found
        names = [s.name for s in segments] + base.by_hand
        for segment in segments:
            if problem := segment.problem():
                self.status.setText(f"{segment.name}: {problem}.")
                self.fill_segments()
                return False
            if names.count(segment.name) > 1:
                self.status.setText(f"There is more than one segment named {segment.name}.")
                self.fill_segments()
                return False
        base.segments = segments
        try:
            base.write(path)
            self.memory = mem.Base.read(path)
        except (OSError, UnicodeDecodeError) as error:
            self.status.setText(f"The base A2L could not be written: {error}")
            self.load_base()
            return False
        self.status.setText("")
        self.fill_segments()
        if self._path(self.config_path) is not None:
            self.save()  # the command, which now starts from the base
        return True

    def _taken(self) -> set[str]:
        if self.memory is None:
            return set()
        return {s.name for s in self.memory.segments} | set(self.memory.by_hand)

    def add_segment(self) -> None:
        name = mem.segment_name("segment", self._taken())
        current = self.memory.segments if self.memory else []
        self.write_segments([*current, mem.Segment(name, size=NEW_SIZE)])

    def add_section(self, section: mem.Section) -> None:
        """A segment over one of the ELF's sections, named after it."""
        name = mem.segment_name(section.name, self._taken())
        segment = mem.Segment(name, section.kind, section.memory, section.address, section.size,
                              description=section.name)  # fmt: skip
        current = self.memory.segments if self.memory else []
        self.write_segments([*current, segment])

    def remove_segments(self) -> None:
        rows = {index.row() for index in self.segments.selectionModel().selectedRows()}
        if not rows or self.memory is None:
            self.status.setText("Select the segments first.")
            return
        kept = [s for row, s in enumerate(self.memory.segments) if row not in rows]
        self.write_segments(kept)

    def _fill_sections(self, menu: QMenu, add) -> None:
        """A menu of the ELF's sections, each given to add when chosen."""
        menu.clear()
        if not self.sections:
            menu.addAction("No ELF with sections chosen").setEnabled(False)
        for section in self.sections:
            text = f"{section.name}\t0x{section.address:X}, 0x{section.size:X} bytes"
            action = menu.addAction(text)
            action.triggered.connect(lambda _checked=False, s=section: add(s))

    def _read_sections(self, elf: Path | None) -> None:
        try:
            self.sections = mem.sections(elf) if elf is not None and elf.is_file() else []
        except OSError:
            self.sections = []

    def _segment_at(self, row: int) -> mem.Segment | str:
        """The segment a row of the table now says, or why it is not one."""

        def text(column: int) -> str:
            item = self.segments.item(row, column)
            return item.text().strip() if item else ""

        address, size, pages = (mem.number(text(c)) for c in (S_ADDRESS, S_SIZE, S_PAGES))
        if address is None or size is None or pages is None:
            return "the address, size and pages are numbers, 0x before hex"
        kind = self.segments.cellWidget(row, S_KIND).currentText()
        memory = self.segments.cellWidget(row, S_MEMORY).currentText()
        return mem.Segment(text(S_NAME), kind, memory, address, size, pages, text(S_DESCRIPTION))

    def _row_changed(self, row: int) -> None:
        if self.memory is None or not 0 <= row < len(self.memory.segments):
            return
        segment = self._segment_at(row)
        if isinstance(segment, str):
            self.status.setText(f"{self.memory.segments[row].name}: {segment}.")
            self.fill_segments()
            return
        segments = list(self.memory.segments)
        segments[row] = segment
        self.write_segments(segments)

    def _segment_edited(self, item: QTableWidgetItem) -> None:
        if not self._filling:
            self._row_changed(item.row())

    def _segment_chosen(self, box: QComboBox) -> None:
        if self._filling:
            return
        for row in range(self.segments.rowCount()):
            boxes = (self.segments.cellWidget(row, S_KIND), self.segments.cellWidget(row, S_MEMORY))
            if box in boxes:
                self._row_changed(row)
                return

    # --- variables by section or range -----------------------------------------------------
    def _bounds(self) -> dict[str, tuple[int, int]]:
        return {s.name: (s.address, s.address + s.size) for s in self.sections}

    def picked(self, name: str) -> str | None:
        """The kind the first rule that takes a variable makes it; None if none does."""
        variable = self.variables.get(name)
        if variable is None:
            return None
        bounds = self._bounds()
        rule = next((r for r in self.config.rules if r.picks(variable.address, bounds)), None)
        return rule.kind if rule else None

    def clashes(self) -> list[str]:
        """Variables chosen as one kind and taken by a rule as the other: a2ltool makes both."""
        bounds = self._bounds()
        out = []
        for name, item in self.config.items.items():
            variable = self.variables.get(name)
            if variable is not None and any(
                r.kind != item.kind and r.picks(variable.address, bounds) for r in self.config.rules
            ):
                out.append(name)
        return out

    def fill_rules(self) -> None:
        """The rules table made to show the rules; its cells kept and set, as the memory's are."""
        self._filling, was = True, self._filling
        bounds = self._bounds()
        rules = self.config.rules
        self.rules_table.setRowCount(len(rules))
        editable = Qt.ItemIsSelectable | Qt.ItemIsEnabled | Qt.ItemIsEditable
        fixed = Qt.ItemIsSelectable | Qt.ItemIsEnabled
        for row, rule in enumerate(rules):
            count = sum(rule.picks(v.address, bounds) for v in self.variables.values())
            if rule.section:  # the section's bounds, shown where the ELF has it
                start, end = bounds.get(rule.section, (None, None))
            else:
                start, end = rule.start, rule.end
            cells = {
                R_SECTION: (rule.section, editable if rule.section else fixed),
                R_START: (
                    "" if start is None else f"0x{start:X}",
                    fixed if rule.section else editable,
                ),
                R_END: ("" if end is None else f"0x{end:X}", fixed if rule.section else editable),
                R_COUNT: (str(count), fixed),
            }
            for column, (text, flags) in cells.items():
                if (item := self.rules_table.item(row, column)) is None:
                    item = QTableWidgetItem()
                    self.rules_table.setItem(row, column, item)
                item.setText(text)
                item.setFlags(flags)
            box = self.rules_table.cellWidget(row, R_AS)
            if box is None:
                box = QComboBox()
                for kind in cfg.KINDS:
                    box.addItem(SHOWN[kind], kind)
                box.currentIndexChanged.connect(lambda _i, box=box: self._rule_chosen(box))
                self.rules_table.setCellWidget(row, R_AS, box)
            box.setCurrentIndex(cfg.KINDS.index(rule.kind))
        self._note_rules()
        self._filling = was

    def _note_rules(self) -> None:
        if self.config.rules_by_hand:
            text = "The rules are written by hand in the configuration, and left as they are."
        elif clashes := self.clashes():
            text = (
                f"Chosen as one kind and taken by a rule as the other, so a2ltool makes both: "
                f"{', '.join(clashes)}."
            )
        else:
            text = ""
        self.rules_note.setText(text)

    def write_rules(self, rules: list[cfg.Rule]) -> bool:
        """The rules checked and kept in the configuration, with the command."""
        if self.config.rules_by_hand:
            self.status.setText("The rules are written by hand in the configuration.")
            self.fill_rules()
            return False
        for rule in rules:
            if problem := rule.problem():
                self.status.setText(f"{rule.section or 'A range'}: {problem}.")
                self.fill_rules()
                return False
        before = list(self.config.rules)
        self.config.set_rules(rules)
        if not self.save():
            self.config.set_rules(before)
            self.fill_rules()
            return False
        self.status.setText("")
        self.fill_rules()
        for name in self.rows:
            self._show(name)
        self._apply_filter()
        self._count()
        return True

    def add_section_rule(self, section: mem.Section) -> None:
        self.write_rules([*self.config.rules, cfg.Rule("MEASURE", section.name)])

    def add_range_rule(self, section: mem.Section) -> None:
        rule = cfg.Rule("MEASURE", start=section.address, end=section.address + section.size)
        self.write_rules([*self.config.rules, rule])

    def remove_rules(self) -> None:
        rows = {index.row() for index in self.rules_table.selectionModel().selectedRows()}
        if not rows:
            self.status.setText("Select the rules first.")
            return
        self.write_rules([r for row, r in enumerate(self.config.rules) if row not in rows])

    def _rule_at(self, row: int) -> cfg.Rule | str:
        rule = self.config.rules[row]
        kind = self.rules_table.cellWidget(row, R_AS).currentData()
        if rule.section:
            return cfg.Rule(kind, self.rules_table.item(row, R_SECTION).text().strip())
        start, end = (mem.number(self.rules_table.item(row, c).text()) for c in (R_START, R_END))
        if start is None or end is None:
            return "the start and end are addresses, 0x before hex"
        return cfg.Rule(kind, start=start, end=end)

    def _rule_row_changed(self, row: int) -> None:
        if not 0 <= row < len(self.config.rules):
            return
        rule = self._rule_at(row)
        if isinstance(rule, str):
            self.status.setText(f"{rule[0].upper()}{rule[1:]}.")
            self.fill_rules()
            return
        rules = list(self.config.rules)
        rules[row] = rule
        self.write_rules(rules)

    def _rule_edited(self, item: QTableWidgetItem) -> None:
        if not self._filling:
            self._rule_row_changed(item.row())

    def _rule_chosen(self, box: QComboBox) -> None:
        if self._filling:
            return
        for row in range(self.rules_table.rowCount()):
            if self.rules_table.cellWidget(row, R_AS) is box:
                self._rule_row_changed(row)
                return

    # --- the tree ------------------------------------------------------------------------
    def fill(self) -> None:
        """The tree made again from the ELF's variables and the configuration."""
        self._filling = True
        self.tree.clear()
        self.rows = {}
        groups: dict[tuple[str, ...], QTreeWidgetItem] = {}

        def parent_of(path: tuple[str, ...]) -> QTreeWidgetItem | None:
            if not path:
                return None
            if path not in groups:
                group = QTreeWidgetItem([path[-1]])
                above = parent_of(path[:-1])
                (above.addChild if above else self.tree.addTopLevelItem)(group)
                groups[path] = group
            return groups[path]

        names = set(self.variables) | set(self.config.items) | self.config.by_hand
        for name in sorted(names):
            parts = tuple(name.split("."))
            where = parts[:-1] if name in self.variables else (MISSING, *parts[:-1])
            row = QTreeWidgetItem([parts[-1]])
            row.setData(NAME, Qt.UserRole, name)
            row.setToolTip(NAME, name)
            above = parent_of(where)
            (above.addChild if above else self.tree.addTopLevelItem)(row)
            self.rows[name] = row
            self._show(name)
        self._filling = False
        self.fill_rules()
        self._apply_filter()
        self._count()

    def _show(self, name: str) -> None:
        row = self.rows.get(name)
        if row is None:
            return
        self._filling, was = True, self._filling
        variable = self.variables.get(name)
        item = self.config.items.get(name)
        picked = self.picked(name) if name not in self.config.by_hand else None
        if name in self.config.by_hand:
            kind = BY_HAND
        elif item is not None and picked not in (None, item.kind):
            kind = f"{SHOWN[item.kind]}, and {SHOWN[picked].lower()} by rule"
        elif item is not None:
            kind = SHOWN[item.kind]
        elif picked is not None:
            kind = f"{SHOWN[picked]}, by rule"
        else:
            kind = ""
        row.setText(AS, kind)
        shape = "".join(f"[{n}]" for n in variable.dims) if variable else ""
        row.setText(TYPE, f"{variable.data_type}{shape}" if variable else "")
        for column, field in EDITED.items():
            row.setText(column, getattr(item, field) if item else "")
        flags = row.flags() | Qt.ItemIsEditable if item else row.flags() & ~Qt.ItemIsEditable
        row.setFlags(flags)
        self._filling = was

    def _edit(self, row: QTreeWidgetItem, column: int) -> None:
        name = row.data(NAME, Qt.UserRole)
        if name in self.config.items and column in EDITED:
            self.tree.editItem(row, column)

    def _changed(self, row: QTreeWidgetItem, column: int) -> None:
        if self._filling or column not in EDITED:
            return
        name = row.data(NAME, Qt.UserRole)
        item = self.config.items.get(name)
        if item is None:
            return
        changed = replace(item, **{EDITED[column]: row.text(column).strip()})
        if column in (LOW, HIGH) and bool(changed.low) != bool(changed.high):
            # One limit given: the other is the type's own, so a cell at a time works.
            low, high = cfg.type_limits(changed)
            changed = replace(changed, low=changed.low or low, high=changed.high or high)
        if problem := changed.problem():
            self.status.setText(f"{name}: {problem}.")
            self._show(name)
            return
        self.config.set(changed)
        self._show(name)
        if self.save():
            self.status.setText("")

    def _apply_filter(self) -> None:
        test = matcher(self.filter.text().strip())
        only = self.chosen_only.isChecked()
        filtering = bool(self.filter.text().strip()) or only

        def walk(row: QTreeWidgetItem) -> bool:
            name = row.data(NAME, Qt.UserRole)
            if name is not None and row.childCount() == 0:
                chosen = (
                    name in self.config.items
                    or name in self.config.by_hand
                    or self.picked(name) is not None
                )
                shown = test(name) and (chosen or not only)
            else:
                shown = False
                for i in range(row.childCount()):
                    shown = walk(row.child(i)) or shown
                row.setExpanded(filtering and shown)
            row.setHidden(not shown)
            return shown

        for i in range(self.tree.topLevelItemCount()):
            walk(self.tree.topLevelItem(i))

    def _count(self) -> None:
        kinds = [item.kind for item in self.config.items.values()]
        measures, parameters = kinds.count("MEASURE"), kinds.count("PARAMETER")
        by_rule = sum(
            1 for name in self.variables if name not in self.config.items and self.picked(name)
        )
        self.count.setText(
            f"{measures} measurement{'s' * (measures != 1)}, "
            f"{parameters} characteristic{'s' * (parameters != 1)}"
            + (f", {len(self.config.by_hand)} by hand" if self.config.by_hand else "")
            + (f", {by_rule} by rule" if by_rule else "")
        )
        self._note_rules()

    # --- listing the ELF's variables -----------------------------------------------------
    def list_variables(self) -> None:
        elf = self._path(self.elf)
        if elf is None or not elf.is_file():
            self.variables = {}
            self.sections = []
            self.fill()
            return
        self._wanted = elf
        if self.lister.running:
            self.lister.stop()  # _listed starts again with the one wanted
            return
        self._list(elf)

    def _list(self, elf: Path) -> None:
        self._listing = elf
        self._scratch = tempfile.TemporaryDirectory(prefix="a2lgen-list-")
        self.status.setText("Reading the ELF's variables...")
        self.lister.start(listing_args(elf, Path(self._scratch.name) / "all.a2l"))
        self._enable()

    def _listed(self, code: int, output: str) -> None:
        scratch, self._scratch = self._scratch, None
        listed = Path(scratch.name) / "all.a2l" if scratch is not None else None
        if self._wanted is not None and self._wanted != self._listing:
            if scratch is not None:
                scratch.cleanup()
            self._list(self._wanted)
            return
        if code == 0 and listed is not None and listed.is_file():
            self.variables = {v.name: v for v in read_listing(listed.read_text(encoding="utf-8"))}
            self._read_sections(self._listing)
            self.status.setText(f"{len(self.variables)} variables in the ELF.")
        else:
            self.variables = {}
            self.sections = []
            self.output.setPlainText(output)
            self.status.setText(f"The ELF's variables could not be read (exit code {code}).")
        if scratch is not None:
            scratch.cleanup()
        self.fill()
        self._enable()

    # --- running a2ltool -----------------------------------------------------------------
    def _paths(self, need_elf: bool) -> tuple[Path, Path] | None:
        elf, a2l = self._path(self.elf), self._path(self.a2l)
        if need_elf and (elf is None or not elf.is_file()):
            self.status.setText("Choose the ELF file.")
            return None
        if a2l is None:
            self.status.setText("Choose the A2L file.")
            return None
        return elf, a2l

    def base_problem(self, a2l: Path) -> str | None:
        """Why the base A2L cannot be started from, or None: none chosen is fine."""
        base = self._path(self.base)
        if base is None:
            return None
        if not base.is_file():
            return f"The base A2L, {base.name}, is not there."
        if base.resolve() == a2l.resolve():
            return "Create only reads the base A2L: choose another file for the A2L it writes."
        return None

    def may_overwrite(self, path: Path) -> bool:
        """Asked before Create writes over an A2L that is already there."""
        title, text = (
            "Replace the A2L?",
            f"{path.name} is already there. Replace it with a new one?",
        )
        if hasattr(self.app, "ask"):  # pycangui's box, with the question in it on macOS too
            return self.app.ask(title, text, self)
        return QMessageBox.question(self, title, text) == QMessageBox.Yes

    def create(self) -> None:
        if (paths := self._paths(need_elf=True)) is None:
            return
        _elf, a2l = paths
        if not self.config.items and not self.config.by_hand and not self.config.rules:
            self.status.setText("Choose the variables to put in the A2L first.")
            return
        if (problem := self.base_problem(a2l)) is not None:
            self.status.setText(problem)
            return
        if not self.save():
            return
        if a2l.exists() and not self.may_overwrite(a2l):
            return
        self._doing = "create"
        self.output.clear()
        self.status.setText("Running a2ltool: create...")
        self.run.start_file(cfg.args_path(self._path(self.config_path)))
        self._enable()

    def update_a2l(self) -> None:
        if (paths := self._paths(need_elf=True)) is None:
            return
        elf, a2l = paths
        if not a2l.is_file():
            self.status.setText("There is no A2L there to update: Create one first.")
            return
        self._start("update", update_args(a2l, elf, a2l, self.update_kind.currentData()))

    def check(self) -> None:
        if (paths := self._paths(need_elf=False)) is None:
            return
        _elf, a2l = paths
        if not a2l.is_file():
            self.status.setText("There is no A2L there to check.")
            return
        self._start("check", check_args(a2l, self.strict.isChecked()))

    def command_text(self) -> str:
        """The command that makes the A2L as Create does, with no pycangui."""
        args = cfg.args_path(self._path(self.config_path))
        return f'cd "{args.parent}"\na2ltool @{args.name}'

    def copy_command(self) -> None:
        if self._paths(need_elf=True) is None or not self.save():
            return
        QGuiApplication.clipboard().setText(self.command_text())
        self.status.setText("Copied: run it where a2ltool 3.4.2 is installed.")

    def _start(self, doing: str, args: list[str]) -> None:
        self._doing = doing
        self.output.clear()
        self.status.setText(f"Running a2ltool: {doing}...")
        self.run.start(args)
        self._enable()

    def _done(self, code: int, output: str) -> None:
        self.last = (self._doing, code)
        self.output.setPlainText(output)
        if code == 0:
            self.status.setText(f"a2ltool: {self._doing} done.")
            self.app.log(f"a2ltool {self._doing}: done")
        else:
            self.status.setText(f"a2ltool: {self._doing} failed (exit code {code}): see below.")
            self.app.warn(f"a2ltool {self._doing} failed, exit code {code}")
        self._enable()

    def _enable(self) -> None:
        idle = not self.run.running
        for button in (self.create_button, self.update_button, self.check_button):
            button.setEnabled(idle)
        self.stop_button.setEnabled(not idle)
        self.read_button.setEnabled(not self.lister.running)

    def shutdown(self) -> None:
        """A run left going when the pane goes is stopped: nobody would see what came of it."""
        self.run.stop()
        self.lister.stop()
