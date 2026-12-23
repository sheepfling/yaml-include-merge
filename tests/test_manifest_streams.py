"""Round trips between the manifest writer and both document modes."""

from collections.abc import Callable, Iterator
from copy import deepcopy
from dataclasses import FrozenInstanceError
from io import StringIO
from pathlib import Path

import pytest
import yaml
from yaml.composer import ComposerError

from examples.manifest_stream import load_example
from yaml_compose import (
    Include,
    IncludeRaw,
    IncludeTable,
    IncludeText,
    LineRange,
    YamlConfigLoader,
    dump,
    dump_all,
    load_yaml_all,
    load_yaml_file,
    load_yaml_file_all,
)


def test_structured_manifest(tmp_path: Path) -> None:
    path = tmp_path / "config.yaml"
    dump(
        {
            "pointer": Include("events#1.yaml", documents="all", json_pointer="/1/a~1b"),
            "matches": Include("events#1.yaml", documents="all", json_path="$[*]['a/b']"),
            "root": Include("a.json", documents="single", json_pointer=""),
            "files": Include(sources=["b.json", {"glob": "*.json"}, {"path": "a.json"}], json_pointer="/name"),
            "text": IncludeText("notes", encoding="latin-1", lines={"start": 2, "end": 2}),
            "bytes": IncludeRaw("notes", offset=0, length=0),
            "all_bytes": IncludeRaw("notes"),
            "all_text": IncludeText("b.json"),
            "rows": IncludeTable("rows.csv"),
        },
        path,
    )
    # These files need only exist when the manifest is loaded.
    dump_all([{"a/b": "first"}, {"a/b": "last"}], tmp_path / "events#1.yaml")
    (tmp_path / "a.json").write_bytes(b'{"name":"a"}')
    (tmp_path / "b.json").write_bytes(b'{"name":"b"}')
    (tmp_path / "notes").write_bytes(b"head\ncaf\xe9\ntail")
    (tmp_path / "rows.csv").write_bytes(b"a,02\n")
    assert load_yaml_file(path) == {
        "pointer": "last",
        "matches": ["first", "last"],
        "root": {"name": "a"},
        "files": ["b", "a", "b", "a"],
        "text": "café\n",
        "bytes": b"",
        "all_bytes": b"head\ncaf\xe9\ntail",
        "all_text": '{"name":"b"}',
        "rows": [["a", "02"]],
    }


@pytest.mark.parametrize("documents", [[], [None], [[1, 2]], [None, "---", "...", {"<<<": "literal"}, [1], b"abc"]])
def test_document_shapes(tmp_path: Path, documents: list[object]) -> None:
    path = tmp_path / "stream.yaml"
    dump_all(iter(documents), path)
    text = path.read_text(encoding="utf-8")
    assert text.count("%LOADER YamlCompose") == int(bool(documents))
    assert load_yaml_file_all(path) == documents
    assert load_yaml_all(StringIO(text)) == documents
    if len(documents) > 1:
        with pytest.raises(ComposerError):
            load_yaml_file(path)


def test_shared_budget_and_dispatch(tmp_path: Path) -> None:
    path = tmp_path / "stream.yaml"
    dump(4, tmp_path / "item.yaml")
    marker = Include("item.yaml")
    dump_all([marker, marker], path)
    with pytest.raises(yaml.YAMLError, match="maximum include"):
        load_yaml_file_all(path, max_include_files=1)
    with pytest.raises(yaml.YAMLError, match="!include"):
        load_yaml_file_all(path, loader_tag=None)
    loader = YamlConfigLoader(max_include_files=2)
    assert loader.load_file_all(path) == [4, 4]
    assert loader.load_stream_all(StringIO(path.read_text(encoding="utf-8")), source_path=path) == [4, 4]


@pytest.mark.parametrize("header", ["", "%LOADER YamlCompose\n"])
def test_document_boundaries(header: str) -> None:
    assert load_yaml_all(StringIO(header + "--- &a 1\n--- &a 2\n---\n")) == [1, 2, None]
    with pytest.raises(yaml.YAMLError, match="undefined alias"):
        load_yaml_all(StringIO(header + "--- &a 1\n--- *a\n"))
    with pytest.raises(yaml.YAMLError, match="duplicate"):
        load_yaml_all(StringIO(header + "--- ok\n---\nx: 1\nx: 2\n"))


@pytest.mark.parametrize(
    "make_marker",
    [
        lambda: Include("a", json_pointer="/x", json_path="$"),
        lambda: Include("a", json_pointer="bad"),
        lambda: Include(sources=[]),
        lambda: Include(sources=[{"glob": "C:bad/*"}]),
        lambda: Include(sources=[{"glob": "*", "path": "a"}]),
        lambda: IncludeRaw("a", offset=-1),
        lambda: IncludeRaw("a", length=True),
        lambda: Include("a", json_path=""),
        lambda: Include(sources=[{"unknown": "x"}]),
    ],
)
def test_invalid_later_marker_preserves_file(tmp_path: Path, make_marker: Callable[[], object]) -> None:
    def documents() -> Iterator[object]:
        yield 1
        yield make_marker()

    path = tmp_path / "original"
    path.write_bytes(b"original")
    with pytest.raises(ValueError):
        make_marker()
    with pytest.raises(ValueError):
        dump_all(documents(), path)
    assert path.read_bytes() == b"original"


def test_sources_are_snapshots(tmp_path: Path) -> None:
    pattern = {"glob": "*.json"}
    sources = [pattern]
    marker = Include(sources=sources)
    pattern["glob"] = "*.yaml"
    sources.clear()
    assert marker.sources == ({"glob": "*.json"},)
    assert deepcopy(marker) == marker
    destination = tmp_path / "main.yaml"
    dump(marker, destination)
    assert "*.json" in destination.read_text(encoding="utf-8")


def test_bare_mapping_is_not_a_source_sequence() -> None:
    with pytest.raises(ValueError, match="sequence"):
        # Exercise invalid input from untyped callers.
        Include(sources={"glob": "*.yaml"})  # pyright: ignore[reportArgumentType]


def test_source_forms_are_exclusive() -> None:
    with pytest.raises(ValueError):
        Include()
    with pytest.raises(ValueError):
        Include("one", sources=["two"])
    with pytest.raises(ValueError):
        Include(sources="one")


def test_manifest_stream_example() -> None:
    assert load_example() == [{"last": "finished"}, {"names": ["started", "finished"]}]


@pytest.mark.parametrize("name", ["https://example.invalid/a", "a\x00b"])
def test_reject_nonlocal_sources(name: str) -> None:
    with pytest.raises(ValueError):
        Include(name)


@pytest.mark.parametrize("lines", [{"start": 0}, {"end": -1}, {"start": True}, {"start": 2, "end": 1}, {"step": 2}])
def test_text_marker_rejects_invalid_lines_at_construction(lines: dict[str, int]) -> None:
    with pytest.raises(ValueError, match="lines"):
        IncludeText("notes", lines=lines)


@pytest.mark.parametrize("encoding", ["", "hex", "locale", "not-a-real-encoding"])
def test_text_marker_rejects_invalid_codec_at_construction(encoding: str) -> None:
    with pytest.raises(ValueError, match="encoding"):
        IncludeText("notes", encoding=encoding)


def test_text_marker_freezes_legacy_input(tmp_path: Path) -> None:
    bounds = {"start": 2, "end": 3}
    marker = IncludeText("notes", lines=bounds)
    bounds["start"] = 4
    assert marker.lines == LineRange(start=2, end=3)
    assert marker.lines is not None
    assert marker.lines.start == 2
    assert marker == IncludeText("notes", lines=LineRange(start=2, end=3))
    with pytest.raises(FrozenInstanceError):
        marker.lines.start = 0  # pyright: ignore[reportAttributeAccessIssue]
    (tmp_path / "notes").write_bytes(b"one\r\ntwo\rthree\nfour")
    manifest = tmp_path / "main.yaml"
    dump_all(
        [marker, IncludeText("notes", lines=LineRange(end=1)), IncludeText("notes", lines=LineRange(start=4))], manifest
    )
    assert load_yaml_file_all(manifest) == ["two\rthree\n", "one\r\n", "four"]


def test_line_range_value_semantics() -> None:
    entire = LineRange()
    assert entire
    assert len({entire, LineRange(), LineRange(start=1)}) == 2
    assert entire != {}
    text = "a\u2028b\r\nc\rd\n"
    assert entire.select(text) == text
    assert LineRange(end=1).select(text) == "a\u2028b\r\n"
    assert LineRange(start=10**100).select(text) == ""
    assert LineRange(end=10**100).select(text) == text


@pytest.mark.parametrize(
    ("bounds", "expected"),
    [(LineRange(), {}), (LineRange(start=1), {"start": 1}), (LineRange(end=2), {"end": 2})],
)
def test_writer_preserves_omitted_bounds(tmp_path: Path, bounds: LineRange, expected: dict[str, int]) -> None:
    marker = IncludeText("notes", lines=bounds)
    assert marker.lines is bounds
    path = tmp_path / "manifest.yaml"
    dump(marker, path)
    text = path.read_text(encoding="utf-8")
    assert "!include-text" in text
    assert yaml.safe_load(text.replace("!include-text", "")) == {"path": "notes", "lines": expected}
