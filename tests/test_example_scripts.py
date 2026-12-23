"""Exercise the cookbook like a user running scripts from another directory."""

import ast
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPTS = sorted((Path(__file__).parents[1] / "examples").glob("*.py"))


@pytest.mark.parametrize("script", SCRIPTS, ids=[path.stem for path in SCRIPTS])
def test_cookbook_script(script: Path, repo_root: Path, tmp_path: Path) -> None:
    index = (script.parent / "README.md").read_text(encoding="utf-8")
    assert f"]({script.name})" in index
    result = subprocess.run(
        [sys.executable, str(script)],
        cwd=tmp_path,
        env=dict(os.environ, PYTHONPATH=str(repo_root / "src")),
        capture_output=True,
        text=True,
        check=True,
        timeout=30,
    )
    output = result.stdout.strip()
    assert output
    assert not list(tmp_path.iterdir())
    if script.stem == "include_csv":
        assert ast.literal_eval(output) == {
            "people": [["name", "note"], ["Ada", "likes, commas"], ["Grace", "first line\nsecond line"]]
        }
    elif script.stem == "select_lines":
        assert ast.literal_eval(output) == {"colors": "Red\nBlue\n"}
    elif script.stem == "write_manifest":
        assert "!deep-merge '<<<': !include 'defaults.yaml'" in output
        assert output.endswith("Resolved: {'service': {'host': 'localhost', 'port': 443}}")
    elif script.stem == "writer_paths":
        assert "preserve\n" in output and "relative\n" in output and "absolute\n" in output
        references = [line for line in output.splitlines() if line.startswith("service: !include ")]
        preserved, relative, absolute = references
        assert preserved == "service: !include 'defaults.yaml'"
        assert relative == "service: !include '../defaults.yaml'"
        target = Path(absolute.removeprefix("service: !include '").removesuffix("'"))
        assert target.is_absolute() and target.name == "defaults.yaml"
        assert output.count("Resolved: {'service': {'port': 8080}}") == 3
    elif script.stem == "portable_bundle":
        expected = {"services": {"api": {"port": 443}}}
        assert output.splitlines() == [f"folder {expected}", f"extracted {expected}"]
    elif script.stem == "handle_errors":
        assert "include file 'missing.yaml' was not found" in output
        assert "cannot select '$.['" in output
        assert output.count("main.yaml:3:10 -> service.yaml") == 2
        assert "service.yaml:3:7 -> missing.yaml" in output
        assert "service.yaml:3:7 -> settings.json" in output


def test_readme_quickstarts(repo_root: Path, tmp_path: Path) -> None:
    """Run the published snippets and compare their output with the adjacent comments."""
    readme = (repo_root / "README.md").read_text(encoding="utf-8")
    generated, handwritten, stream, bundle = re.findall(r"```python\n(.*?)```", readme, re.DOTALL)

    def run(code: str, directory: Path) -> None:
        result = subprocess.run(
            [sys.executable, "-c", code],
            cwd=directory,
            env=dict(os.environ, PYTHONPATH=str(repo_root / "src")),
            capture_output=True,
            text=True,
            check=True,
            timeout=30,
        )
        assert result.stdout.splitlines() == re.findall(r"^# (.+)$", code, re.MULTILINE)

    run(generated, tmp_path)
    run(bundle, tmp_path)
    site = tmp_path / "handwritten"
    site.mkdir()
    for name, content in re.findall(r"```yaml\n# ([\w.]+)\n(.*?)```", readme, re.DOTALL):
        fixture = repo_root / "examples" / "quickstart" / name
        assert content == fixture.read_text(encoding="utf-8")
        (site / name).write_text(content, encoding="utf-8")
    run(handwritten, site)
    run(bundle, site)
    run(stream, tmp_path)
