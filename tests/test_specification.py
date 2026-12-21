"""Execute the language-neutral examples against the Python binding."""

import base64
import json
import struct
from pathlib import Path
from typing import Any, cast

import pytest
import yaml

from yaml_compose import COMPOSE_LOADER_TAG, UNSET, Include, dump_all, load_yaml_file, load_yaml_file_all

CORPUS = Path(__file__).parents[1] / "docs" / "sdc" / "cases.jsonl"
CASES: list[dict[str, Any]] = [json.loads(line) for line in CORPUS.read_text(encoding="utf-8").splitlines()]


def _typed(value: object) -> dict[str, object]:
    if value is None:
        return {"kind": "null"}
    if isinstance(value, bool):
        return {"kind": "bool", "value": value}
    if isinstance(value, int):
        return {"kind": "int", "value": str(value)}
    if isinstance(value, float):
        return {"kind": "real", "value": struct.pack(">d", value).hex()}
    if isinstance(value, str):
        return {"kind": "string", "value": value}
    if isinstance(value, bytes):
        return {"kind": "bytes", "value": base64.b64encode(value).decode("ascii")}
    if isinstance(value, list):
        return {"kind": "list", "value": [_typed(v) for v in cast(list[object], value)]}
    if isinstance(value, dict):
        items = cast(dict[object, object], value)
        assert all(isinstance(key, str) for key in items)
        mapping = cast(dict[str, object], value)
        return {"kind": "map", "value": [[key, _typed(mapping[key])] for key in sorted(mapping)]}
    raise TypeError(type(value))


def test_case_ids() -> None:
    assert CASES and len({case["id"] for case in CASES}) == len(CASES)


@pytest.mark.parametrize("case", CASES, ids=[case["id"] for case in CASES])
def test_specification(case: dict[str, Any], tmp_path: Path) -> None:
    assert ("expect" in case) != (case.get("reject") is True)
    root = tmp_path / "main.yaml"
    for name, payload in case.get("files", {}).items():
        path = (tmp_path / name).resolve()
        assert path.is_relative_to(tmp_path.resolve()) and path != root.resolve()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(
            payload.encode("utf-8") if isinstance(payload, str) else base64.b64decode(payload["base64"], validate=True)
        )
    if "emit" in case:
        dump_all(
            (Include(**options) for options in case["emit"]),
            root,
            path_mode=case.get("path_mode", "preserve"),
            source_root=tmp_path / case["source_root"] if "source_root" in case else None,
        )
        if "emitted_paths" in case:
            paths = yaml.load_all(root.read_text(encoding="utf-8"), Loader=yaml.BaseLoader)
            assert list(paths) == [name.replace("{root}", tmp_path.as_posix()) for name in case["emitted_paths"]]
    else:
        root.write_bytes(case["document"].encode("utf-8"))
    read = load_yaml_file_all if case.get("all", False) else load_yaml_file
    assert case["mode"] in {"compose", "dispatch"}
    mode = COMPOSE_LOADER_TAG if case["mode"] == "compose" else UNSET
    try:
        result = read(root, loader_tag=mode, max_include_files=case.get("max_include_files", UNSET))
    except yaml.YAMLError:
        if not case.get("reject"):
            raise
    else:
        assert "expect" in case, f"expected rejection, got {result!r}"
        assert _typed(result) == case["expect"]
