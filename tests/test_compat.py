"""The TOML implementation matches the running interpreter."""

import sys

from yaml_compose._compat import tomllib


def test_toml_runtime_dependency() -> None:
    assert tomllib.__name__ == ("tomllib" if sys.version_info >= (3, 11) else "tomli")
    assert tomllib.loads("value = 1") == {"value": 1}
