"""Writer path modes operate on references only, without resolver access."""

import os
from pathlib import Path
from typing import cast

import pytest
import yaml

from yaml_compose import (
    DeepMerge,
    Include,
    IncludeRaw,
    IncludeTable,
    IncludeText,
    WriterPathMode,
    dump,
    dump_all,
    load_yaml_file,
    load_yaml_file_all,
)


@pytest.mark.parametrize("marker", [Include, IncludeRaw, IncludeText, IncludeTable])
def test_native_absolute_input(tmp_path: Path, marker: type[Include | IncludeRaw | IncludeText | IncludeTable]) -> None:
    output = tmp_path / "main.yaml"
    name = str(tmp_path / "data" / "missing#%20.txt")
    ref = marker(name)
    dump(ref, output)
    assert yaml.load(output.read_text(encoding="utf-8"), Loader=yaml.BaseLoader) == name
    dump(ref, output, path_mode="relative", source_root=tmp_path / "elsewhere")
    assert "./data/missing#%20.txt" in output.read_text(encoding="utf-8")
    assert not (tmp_path / "data").exists()


def test_move_tree_and_override_search(tmp_path: Path) -> None:
    project = tmp_path / "project"
    project.mkdir()
    data = project / "data"
    data.mkdir()
    (data / "config.yaml").write_bytes(b"x: !include nested.yaml\n")
    (data / "nested.yaml").write_bytes(b"42")
    other = tmp_path / "other"
    other.mkdir()
    (other / "data").mkdir()
    (other / "data" / "config.yaml").write_bytes(b"x: 0")
    dump({DeepMerge(): Include("config.yaml")}, project / "main.yaml", source_root=data, path_mode="relative")
    moved = project.rename(tmp_path / "moved")
    assert load_yaml_file(moved / "main.yaml", search_paths=[other], include_search="search-first") == {"x": 42}
    assert (moved / "data" / "config.yaml").read_bytes() == b"x: !include nested.yaml\n"


@pytest.mark.parametrize("mode", ["relative", "absolute"])
def test_stream_and_collections(tmp_path: Path, mode: WriterPathMode) -> None:
    base = tmp_path / "src"
    base.mkdir()
    out = tmp_path / "build"
    out.mkdir()
    manifest = out / "main.yaml"
    sources: list[str | dict[str, str]] = ["b.yaml", {"path": "a.yaml"}, {"glob": "**/[ab].yaml"}]
    doc = {
        "files": Include(sources=sources, json_pointer="/name"),
        "names": Include("a.yaml", json_path="$.name"),
        "rows": IncludeTable("rows.csv"),
        "text": IncludeText("notes", lines={"end": 1}),
        "bytes": IncludeRaw("notes", length=2),
        "literal": "a.yaml",
    }
    dump_all([doc, Include("a.yaml")], manifest, path_mode=mode, source_root=base)
    text = manifest.read_text(encoding="utf-8")
    prefix = "../src" if mode == "relative" else base.as_posix()
    for name in ["a.yaml", "b.yaml", "**/[ab].yaml", "rows.csv", "notes"]:
        assert f"{prefix}/{name}" in text
    assert sources == ["b.yaml", {"path": "a.yaml"}, {"glob": "**/[ab].yaml"}]
    (base / "a.yaml").write_bytes(b"name: A")
    (base / "b.yaml").write_bytes(b"name: B")
    (base / "notes").write_bytes(b"one\ntwo")
    (base / "rows.csv").write_bytes(b"a,02\n")
    with pytest.raises(yaml.YAMLError, match="outside"):
        load_yaml_file_all(manifest)
    if mode == "absolute":
        with pytest.raises(yaml.YAMLError, match=r"absolute|relative"):
            load_yaml_file_all(manifest, allowed_roots=[base], allow_absolute_includes=False)
    assert load_yaml_file_all(manifest, allowed_roots=[base]) == [
        {
            "files": ["B", "A", "A", "B"],
            "names": ["A"],
            "rows": [["a", "02"]],
            "text": "one\n",
            "bytes": b"on",
            "literal": "a.yaml",
        },
        {"name": "A"},
    ]


def test_default_origin_is_output_directory(tmp_path: Path) -> None:
    manifest = tmp_path / "main.yaml"
    dump(Include("a.yaml"), manifest, path_mode="absolute")
    assert (tmp_path / "a.yaml").as_posix() in manifest.read_text(encoding="utf-8")
    dump(Include("a.yaml"), manifest, path_mode="relative")
    assert "./a.yaml" in manifest.read_text(encoding="utf-8")


def test_errors_before_write(tmp_path: Path) -> None:
    output = tmp_path / "original"
    output.write_bytes(b"original")
    with pytest.raises(ValueError, match="path_mode"):
        dump_all([], output, path_mode=cast(WriterPathMode, "unknown"))
    with pytest.raises(ValueError, match="wildcard"):
        dump_all([1, Include(sources=[{"glob": "*/../x"}])], output, path_mode="relative")
    with pytest.raises(ValueError, match="metacharacters"):
        dump(Include(sources=[{"glob": "*.yaml"}]), output, source_root=tmp_path / "[data]", path_mode="absolute")
    assert output.read_bytes() == b"original"


@pytest.mark.skipif(os.name != "nt", reason="Windows drive semantics")
def test_cross_drive_relative_fails(tmp_path: Path) -> None:
    drive = "Y:" if tmp_path.drive.upper() == "Z:" else "Z:"
    with pytest.raises(ValueError):
        dump(Include(drive + "/config.yaml"), tmp_path / "main.yaml", path_mode="relative")


@pytest.mark.parametrize("marker", [Include, IncludeTable, IncludeRaw, IncludeText])
def test_foreign_absolute_is_never_silently_rebased(
    marker: type[Include | IncludeTable | IncludeRaw | IncludeText],
) -> None:
    with pytest.raises(ValueError, match="native absolute path"):
        marker("/base.yaml" if os.name == "nt" else "C:/base.yaml")


def test_absolute_glob_to_relative_keeps_pattern_and_duplicates(tmp_path: Path) -> None:
    output = tmp_path / "main.yaml"
    name = str(tmp_path / "files" / "**" / "*.json")
    ref = Include(sources=[{"glob": name}, {"glob": name}])
    dump(ref, output, path_mode="relative")
    assert output.read_text(encoding="utf-8").count("./files/**/*.json") == 2
    assert not (tmp_path / "files").exists()
