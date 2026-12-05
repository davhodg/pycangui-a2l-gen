# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 davhodg
"""a2ltool's arguments, and a2ltool itself run on the test ELF.

Needs a2ltool built into the plugin: python build/build.py.
"""

import re
import subprocess
from pathlib import Path

import pytest

from a2lgen import a2ltool
from a2lgen.a2ltool import check_args, listing_args, read_listing, update_args

ROOT = Path(__file__).resolve().parents[1]
FOLDER = ROOT / "a2lgen"
ELF = Path(__file__).parent / "data" / "demo.elf"


def built() -> Path:
    found = a2ltool.program(FOLDER)
    if not found.is_file():
        pytest.fail(f"{found.name} is not built: python build/build.py")
    return found


def run(args: list[str], tmp_path: Path) -> subprocess.CompletedProcess:
    """a2ltool as the plugin runs it: its arguments in a response file."""
    response = a2ltool.write_response(args, tmp_path / "args.txt")
    return subprocess.run(
        [str(built()), f"@{response}"], capture_output=True, text=True, check=False, timeout=60
    )


def names(a2l: Path, block: str) -> set[str]:
    """The names of an A2L's MEASUREMENTs or CHARACTERISTICs."""
    return set(re.findall(rf"/begin {block}\s+(\S+)", a2l.read_text(encoding="utf-8")))


def listed(tmp_path: Path):
    out = tmp_path / "all.a2l"
    done = run(listing_args(ELF, out), tmp_path)
    assert done.returncode == 0, done.stdout
    return {variable.name: variable for variable in read_listing(out.read_text(encoding="utf-8"))}


def test_update_takes_only_what_a2ltool_takes():
    assert update_args(Path("a.a2l"), Path("b.elf"), Path("a.a2l"), "ADDRESSES")[4] == "ADDRESSES"
    with pytest.raises(ValueError):
        update_args(Path("a.a2l"), Path("b.elf"), Path("a.a2l"), "SOME")


def test_every_variable_is_listed_with_its_type_size_and_address(tmp_path):
    found = listed(tmp_path)
    assert {"meas_battery_mv", "meas_motor.speed", "meas_motor.torque", "cal_table"} <= set(found)
    assert "meas_motor" not in found, "a structure is its members"
    assert found["meas_flags"].data_type == "UBYTE" and found["meas_flags"].dims == (4,)
    assert found["cal_gain"].data_type == "FLOAT32_IEEE" and found["cal_gain"].dims == ()
    assert found["meas_motor.torque"].address == found["meas_motor.speed"].address + 2


def test_paths_reach_a2ltool_as_written(tmp_path):
    """Spaces and quotes in a path, through the response file."""
    where = tmp_path / "with space 'and quotes'"
    where.mkdir()
    assert "meas_battery_mv" in listed(where)


def test_a_broken_a2l_fails_the_check(tmp_path):
    broken = tmp_path / "broken.a2l"
    broken.write_text('ASAP2_VERSION 1 71\n/begin PROJECT p ""\n', encoding="utf-8")
    assert run(check_args(broken), tmp_path).returncode != 0


def test_update_keeps_the_variables_and_writes_the_file(tmp_path):
    out = tmp_path / "all.a2l"
    assert run(listing_args(ELF, out), tmp_path).returncode == 0
    before = names(out, "MEASUREMENT")
    updated = tmp_path / "updated.a2l"
    assert run(update_args(out, ELF, updated), tmp_path).returncode == 0
    assert names(updated, "MEASUREMENT") == before
    assert run(check_args(updated), tmp_path).returncode == 0


def test_arguments_reach_a2ltool_as_written(tmp_path):
    """Backslashes and double quotes through the response file: a regular expression
    with an escape, a double quote and a backslash at its end -- the cases the
    rules for a quoted argument treat differently."""
    out = tmp_path / "out.a2l"
    regex = r'^meas_\w+_mv$|"x\\'
    args = ["--create", "--elffile", str(ELF), "--measurement-regex", regex, "--output", str(out)]
    assert run(args, tmp_path).returncode == 0
    assert names(out, "MEASUREMENT") == {"meas_battery_mv"}


# --- which a2ltool, for this computer ---------------------------------------------------------
@pytest.mark.parametrize(
    ("system", "arch", "name"),
    [
        ("win32", "x86_64", "a2ltool-x86_64.exe"),
        ("win32", "arm64", "a2ltool-arm64.exe"),
        ("linux", "x86_64", "a2ltool-linux-x86_64"),
        ("linux", "arm64", "a2ltool-linux-arm64"),
        ("darwin", "x86_64", "a2ltool-macos"),
        ("darwin", "arm64", "a2ltool-macos"),
    ],
)
def test_each_system_and_processor_has_its_own(tmp_path, system, arch, name):
    (tmp_path / "bin").mkdir()
    (tmp_path / "bin" / name).write_bytes(b"")
    assert a2ltool.program(tmp_path, system, arch) == tmp_path / "bin" / name


def test_windows_on_arm_runs_the_x86_64_one_where_there_is_no_arm64_one(tmp_path):
    (tmp_path / "bin").mkdir()
    (tmp_path / "bin" / "a2ltool-x86_64.exe").write_bytes(b"")
    assert a2ltool.program(tmp_path, "win32", "arm64").name == "a2ltool-x86_64.exe"


def test_this_computers_processor_is_one_the_programs_are_named_for():
    assert a2ltool.machine() in {arch for _system, arch in a2ltool.PROGRAMS}


def test_pycangui_picks_it_where_it_can(app, tmp_path):
    """Plugin API 4: app.program, given the name without the processor."""
    asked = []
    run = a2ltool.Run(tmp_path, find=lambda name: asked.append(name) or built())
    assert run.program() == built()
    assert asked and asked[0].startswith("bin/a2ltool")


def test_none_that_runs_here_is_said_and_nothing_is_started(app, tmp_path):
    def refuse(_name):
        raise ValueError("built for another machine")

    ended = []
    run = a2ltool.Run(tmp_path, find=refuse)
    run.finished.connect(lambda code, said: ended.append(code))
    run.start(["--version"])
    assert ended == [-1] and not run.running
