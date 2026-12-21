"""Exercise portable copies after removing access to the original source tree."""

from pathlib import Path
from zipfile import ZipFile

import pytest
import yaml

from yaml_compose import IncludeLimits, bundle, load_yaml_file, load_yaml_file_all
from yaml_compose._bundle import main


@pytest.mark.parametrize("archive", [False, True])
def test_relocation(tmp_path: Path, archive: bool) -> None:
    source = tmp_path / "project"
    source.mkdir()
    other = tmp_path / "shared"
    other.mkdir()
    (source / "unused.txt").write_bytes(b"unrelated")
    (source / "a.yaml").write_bytes(b"name: first")
    (other / "a.yaml").write_bytes(b"name: external")
    (other / "nested.yaml").write_bytes(b"child: !include ./a.yaml")
    (source / "b.yaml").write_bytes(b"name: second")
    (source / "data.bin").write_bytes(b"\x00\xff\x81\x00")
    (source / "notes").write_bytes(b"one\r\ntwo\r\nthree")
    (source / "table.csv").write_bytes(b"a,02\n")
    root = source / "config.yaml"
    root.write_text(
        "%LOADER YamlCompose\n---\n"
        "shared: &nested !include nested.yaml\n"
        "alias: *nested\n"
        "repeat: !include nested.yaml\n"
        "set: !include {sources: [{glob: '[ab].yaml'}, a.yaml], json_pointer: /name}\n"
        "table: !include-table table.csv\n"
        "notes: !include-text {path: notes, lines: {start: 2, end: 2}}\n"
        "---\n"
        f"blob: !include-raw {{path: '{(source / 'data.bin').as_posix()}', offset: 1, length: 1}}\n",
        encoding="utf-8",
    )
    expected = load_yaml_file_all(root, search_paths=[other])
    output = tmp_path / ("snapshot.zip" if archive else "snapshot")
    result = bundle(root, output, search_paths=[other])
    source.rename(tmp_path / "offline")
    other.rename(tmp_path / "disconnected")
    moved = tmp_path / "standalone"
    if archive:
        assert result == output
        with ZipFile(output) as z:
            assert z.testzip() is None
            assert len(z.namelist()) == 8
            assert all(not name.startswith("/") and ".." not in name.split("/") for name in z.namelist())
            z.extractall(moved)
    else:
        assert result == output / "main.yaml"
        output.rename(moved)
    root_copy = moved / "main.yaml"
    assert load_yaml_file_all(root_copy, allow_absolute_includes=False) == expected
    paths = [p for p in moved.rglob("*") if p.is_file()]
    assert len(paths) == 8
    assert not list(moved.rglob("unused.txt"))
    assert len(list(moved.rglob("a.yaml"))) == 2
    assert next(moved.rglob("data.bin")).read_bytes() == b"\x00\xff\x81\x00"
    assert next(moved.rglob("notes")).read_bytes() == b"one\r\ntwo\r\nthree"
    text = root_copy.read_text(encoding="utf-8")
    assert "glob:" not in text and "json_pointer" in text and str(tmp_path) not in text


def test_yaml_and_opaque_reads_are_distinct(tmp_path: Path) -> None:
    original = b"foo: !include inner.yaml\r\n"
    (tmp_path / "inner.yaml").write_bytes(b"2")
    (tmp_path / "nested.yaml").write_bytes(original)
    root = tmp_path / "main.yaml"
    root.write_bytes(b"config: !include nested.yaml\nbytes: !include-raw nested.yaml\nself: !include-raw main.yaml")
    copied = bundle(root, tmp_path / "out", compose=True)
    assert load_yaml_file(copied) == {"config": {"foo": 2}, "bytes": original, "self": root.read_bytes()}


def test_repeated_glob_and_multi_document_selection(tmp_path: Path) -> None:
    (tmp_path / "one.json").write_bytes(b'{"n":1}')
    (tmp_path / "two.json").write_bytes(b'{"n":2}')
    (tmp_path / "events.yaml").write_bytes(b"---\n!include {sources: [{glob: '*.json'}]}\n---\n!include one.json")
    root = tmp_path / "source.yaml"
    root.write_bytes(b"""%LOADER YamlCompose
---
head: !include {path: events.yaml, documents: all, json_path: '$[0][*].n'}
tail: !include {path: events.yaml, documents: all, json_pointer: /1/n}
""")
    copied = bundle(root, tmp_path / "out")
    assert len(list(copied.parent.rglob("*.json"))) == 2
    assert load_yaml_file(copied) == {"head": [1, 2], "tail": 1}


def test_explicit_merge_and_flow_delete(tmp_path: Path) -> None:
    (tmp_path / "base.yaml").write_bytes(b"a: 1\nb: 2")
    root = tmp_path / "source.yaml"
    root.write_bytes(b"""%LOADER YamlCompose
---
x: {!deep-merge '<<<': !include base.yaml, b: !delete , c: 3}
'<<<': literal
""")
    assert load_yaml_file(bundle(root, tmp_path / "out")) == {"x": {"a": 1, "c": 3}, "<<<": "literal"}


@pytest.mark.parametrize("document", [b"!include missing.yaml", b"!include source.yaml", b"!include ../outside.yaml"])
def test_failed_load_does_not_publish(tmp_path: Path, document: bytes) -> None:
    (tmp_path / "outside.yaml").write_bytes(b"42")
    d = tmp_path / "inputs"
    d.mkdir()
    root = d / "source.yaml"
    root.write_bytes(document)
    target = tmp_path / "out.zip"
    with pytest.raises(yaml.YAMLError):
        bundle(root, target, compose=True)
    assert not target.exists()


def test_limits_and_existing_outputs(tmp_path: Path) -> None:
    root = tmp_path / "source.yaml"
    root.write_bytes(b"!include x.yaml")
    (tmp_path / "x.yaml").write_bytes(b"3")
    output = tmp_path / "out"
    with pytest.raises(yaml.YAMLError, match="maximum include count"):
        bundle(root, output, compose=True, include_limits=IncludeLimits(max_include_files=0))
    assert not output.exists()
    output.mkdir()
    with pytest.raises(FileExistsError):
        bundle(root, output, compose=True)
    archive = tmp_path / "out.zip"
    archive.write_bytes(b"original")
    with pytest.raises(FileExistsError):
        bundle(root, archive, compose=True)
    assert archive.read_bytes() == b"original"


def test_cli_and_ordinary_yaml(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    source = tmp_path / "simple.yaml"
    source.write_bytes(b"# untouched\na: 1\n---\nb: 2")
    output = tmp_path / "nested" / "out"
    assert main([str(source), str(output)]) == 0
    assert capsys.readouterr().out.strip() == str(output / "main.yaml")
    assert (output / "main.yaml").read_bytes() == source.read_bytes()
    with pytest.raises(SystemExit) as caught:
        main([str(source), str(output)])
    assert caught.value.code == 1
    assert "already exists" in capsys.readouterr().err


def test_symlinks_are_confined_and_materialized(tmp_path: Path) -> None:
    project = tmp_path / "project"
    project.mkdir()
    root = project / "main.yaml"
    root.write_bytes(b"%LOADER YamlCompose\n---\n!include link.yaml")
    target = tmp_path / "outside.json"
    target.write_bytes(b'{"nested":true}')
    try:
        (project / "link.yaml").symlink_to(target)
    except OSError as exc:
        pytest.skip(f"symlinks unavailable: {exc}")
    output = tmp_path / "out"
    with pytest.raises(yaml.YAMLError, match="outside"):
        bundle(root, output)
    assert not output.exists()
    copied = bundle(root, output, allowed_roots=[tmp_path])
    assert not any(p.is_symlink() for p in output.rglob("*"))
    assert load_yaml_file(copied) == {"nested": True}


def test_search_order_and_absolute_policy(tmp_path: Path) -> None:
    root = tmp_path / "source.yaml"
    root.write_bytes(b"%LOADER YamlCompose\n---\n!include x.yaml")
    shared = tmp_path / "shared"
    shared.mkdir()
    (tmp_path / "x.yaml").write_bytes(b"local")
    remote = shared / "x.yaml"
    remote.write_bytes(b"shared")
    entry = bundle(root, tmp_path / "out", search_paths=[shared], include_search="search-first")
    assert load_yaml_file(entry) == "shared"
    root.write_text(f"!include '{remote.as_posix()}'", encoding="utf-8")
    with pytest.raises(yaml.YAMLError):
        bundle(root, tmp_path / "out.zip", compose=True, allow_absolute_includes=False)


def test_staging_failure_does_not_publish(tmp_path: Path) -> None:
    root = tmp_path / "main.yaml"
    root.write_bytes(b"!include a")
    (tmp_path / "a").write_bytes(b"!include b")
    (tmp_path / "b").write_bytes(b"1")
    # Longer relative references in the staged YAML exceed this deliberately tight limit.
    with pytest.raises(yaml.YAMLError, match="per-file"):
        bundle(root, tmp_path / "out.zip", compose=True, include_limits=IncludeLimits(max_file_bytes=12))
    assert sorted(p.name for p in tmp_path.iterdir()) == ["a", "b", "main.yaml"]
