"""The local deep merge tag is a key spelling, with the same behavior as <<<."""

from io import StringIO
from pathlib import Path

import pytest
import yaml
from yaml.constructor import ConstructorError

from yaml_compose import DEEP_MERGE_TAG, DeepMerge, Include, dump, dump_all, load_yaml_compose, load_yaml_file_all


@pytest.mark.parametrize("key", ["<<<", "!deep-merge <<<", "!deep-merge '<<<'", '!deep-merge "<<<"'])
def test_equivalent_keys(key: str) -> None:
    text = (
        "a: &a {s: {x: 1, y: 2, obsolete: 3}, t: {old: 1}}\n"
        "b: &b {s: {x: 9, z: 4}}\n"
        "result:\n"
        "  s: {y: 5, obsolete: !delete }\n"
        f"  {key}: [*a, *b]\n"
        "  t: !replace {new: 2}\n"
    )
    assert load_yaml_compose(StringIO(text)) == {
        "a": {"s": {"x": 1, "y": 2, "obsolete": 3}, "t": {"old": 1}},
        "b": {"s": {"x": 9, "z": 4}},
        "result": {"s": {"x": 1, "y": 5, "z": 4}, "t": {"new": 2}},
    }


def test_explicit_shallow_and_deep() -> None:
    text = """shallow: {!!merge '<<': {s: {x: 1}}, s: {y: 2}}
deep: {!deep-merge '<<<': {s: {x: 1}}, s: {y: 2}}
"""
    assert load_yaml_compose(StringIO(text)) == {"shallow": {"s": {"y": 2}}, "deep": {"s": {"x": 1, "y": 2}}}


@pytest.mark.parametrize(
    "text",
    [
        "!deep-merge '<<<': 1",
        "<<: {}\n!deep-merge '<<<': {}",
        "!deep-merge '<<<': {}\n!deep-merge <<<: {}",
        "!deep-merge '<<': {}",
        "<<<: !deep-merge [{a: 1}]",
        "<<<: !!deep-merge [{a: 1}]",
        "!deep-merge {a: 1}",
    ],
)
def test_misplaced_or_duplicate(text: str) -> None:
    with pytest.raises(ConstructorError):
        load_yaml_compose(StringIO(text))


def test_writer_stream(tmp_path: Path) -> None:
    root = tmp_path / "manifest.yaml"
    key = DeepMerge()
    doc = {key: Include("base.yaml", json_pointer="/defaults"), "s": {"y": 2}, "<<<": "literal"}
    dump_all([doc, {key: [{"a": 1}, {"a": 2}]}], root)
    assert root.read_text(encoding="utf-8").count("!deep-merge '<<<':") == 2
    dump({"defaults": {"s": {"x": 1}}}, tmp_path / "base.yaml")
    assert load_yaml_file_all(root) == [{"s": {"x": 1, "y": 2}, "<<<": "literal"}, {"a": 1}]


@pytest.mark.parametrize(
    "doc", [DeepMerge(), [DeepMerge()], {"bad": DeepMerge()}, {DeepMerge(): 1}, {DeepMerge(): [{"x": 1}, "bad"]}]
)
def test_invalid_writer_preserves_file(tmp_path: Path, doc: object) -> None:
    path = tmp_path / "saved.yaml"
    path.write_bytes(b"original")
    with pytest.raises(ValueError, match="DeepMerge"):
        dump(doc, path)
    assert path.read_bytes() == b"original"


def test_tag_is_local_to_composition() -> None:
    assert DEEP_MERGE_TAG == "!deep-merge"
    with pytest.raises(ConstructorError):
        yaml.safe_load("!deep-merge '<<<': {}")
    with pytest.raises(yaml.representer.RepresenterError):
        yaml.safe_dump({DeepMerge(): {}})


@pytest.mark.parametrize(
    "source",
    [
        Include("a.yaml", json_path="$"),
        Include("a.yaml", documents="all"),
        Include("a.yaml", documents="all", json_pointer=""),
        Include(sources=["a.yaml"]),
    ],
)
def test_list_valued_include_is_not_a_merge_source(tmp_path: Path, source: Include) -> None:
    with pytest.raises(ValueError, match="DeepMerge"):
        dump({DeepMerge(): source}, tmp_path / "manifest.yaml")
