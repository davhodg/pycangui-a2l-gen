# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 davhodg
"""The release zip: what it carries, and that pycangui installs it as it is."""

import importlib.util
import json
import os
import shutil
import sys
import zipfile
from pathlib import Path

import pytest
from pycangui.core import plugin_package

from a2lgen import a2ltool

ROOT = Path(__file__).resolve().parents[1]


def load(name: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / "build" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def pack(tmp_path, monkeypatch):
    """pack.py over a copy of the plugin, with stand-ins for the three programs:
    each is built on its own system, so no one machine has them all."""
    module = load("pack")
    root = tmp_path / "repo"
    shutil.copytree(
        ROOT / "a2lgen", root / "a2lgen", ignore=shutil.ignore_patterns("bin", "__pycache__")
    )
    for name in module.LEGAL:
        shutil.copy2(ROOT / name, root / name)
    for name in (*module.PROGRAMS, *module.LICENCES):
        path = root / "a2lgen" / name
        path.parent.mkdir(exist_ok=True)
        path.write_bytes(name.encode())
    monkeypatch.setattr(module, "ROOT", root)
    monkeypatch.setattr(module, "FOLDER", root / "a2lgen")
    monkeypatch.setattr(module, "LISTING", root / "plugins.json")
    return module


def test_every_part_names_the_programs_alike():
    pack, build = load("pack"), load("build")
    assert build.PROGRAMS == a2ltool.PROGRAMS
    assert set(pack.PROGRAMS) == {f"bin/{name}" for name in a2ltool.PROGRAMS.values()}


def test_the_zip_carries_a2ltool_for_each_system_and_its_licence(pack, tmp_path):
    zipped = pack.pack(tmp_path / "a2lgen-0.1.zip")
    with zipfile.ZipFile(zipped) as archive:
        modes = {info.filename: (info.external_attr >> 16) & 0o777 for info in archive.infolist()}
    names = set(modes)
    assert {"a2lgen/plugin.py", "a2lgen/LICENSE", "a2lgen/NOTICE"} <= names
    assert {f"a2lgen/{name}" for name in pack.LICENCES} <= names
    assert all(modes[f"a2lgen/{name}"] == 0o755 for name in pack.PROGRAMS)
    assert not any("__pycache__" in name for name in names)


def test_a_program_missing_is_not_packed(pack, tmp_path):
    (pack.FOLDER / "bin" / "a2ltool-macos").unlink()
    with pytest.raises(SystemExit):
        pack.pack(tmp_path / "a2lgen-0.1.zip")
    assert not (tmp_path / "a2lgen-0.1.zip").exists()


def test_pycangui_installs_it_with_this_systems_program_runnable(pack, tmp_path):
    zipped = pack.pack(tmp_path / "a2lgen-0.1.zip")
    installed = plugin_package.install(zipped, tmp_path / "plugins")
    assert installed.name == "a2lgen"
    found = a2ltool.program(tmp_path / "plugins" / "a2lgen", sys.platform)
    assert found.is_file()
    if os.name == "posix":
        assert os.access(found, os.X_OK)


def test_the_listing_is_written_from_the_release_zip(pack, tmp_path):
    info = pack.read_info()
    version = info["VERSION"]
    zipped = pack.pack(tmp_path / f"a2lgen-{version}.zip")
    assert pack.main(["--list", str(zipped)]) == 0
    (offer,) = json.loads(pack.LISTING.read_text(encoding="utf-8"))["plugins"]
    assert offer["version"] == version and offer["api_version"] == 3
    assert offer["description"] == info["DESCRIPTION"]
    assert offer["url"].endswith(f"/v{version}/a2lgen-{version}.zip")
    assert len(offer["sha256"]) == 64


def test_a_zip_of_another_version_is_not_listed(pack, tmp_path):
    zipped = pack.pack(tmp_path / "a2lgen-9.9.zip")
    assert pack.main(["--list", str(zipped)]) == 1
    assert not pack.LISTING.exists()


def test_a_tag_that_is_not_the_version_is_refused(pack):
    assert pack.main(["v9.9"]) == 1
