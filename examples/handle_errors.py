"""Report the reason and include chain for two common configuration errors."""

from pathlib import Path
from tempfile import TemporaryDirectory

from yaml.constructor import ConstructorError

from yaml_compose import Include, dump, get_include_route, load_yaml_file


def main() -> None:
    """Follow a nested include to a missing file or invalid JSONPath query."""
    with TemporaryDirectory() as directory:
        root = Path(directory)
        manifest = root / "main.yaml"
        dump({"service": Include("service.yaml")}, manifest)
        (root / "settings.json").write_text('{"port": 443}', encoding="utf-8")

        for reference in (Include("missing.yaml"), Include("settings.json", json_path="$.[")):
            dump({"port": reference}, root / "service.yaml")
            try:
                load_yaml_file(manifest)
            except ConstructorError as error:
                print(str(error.problem).splitlines()[0])
                for frame in get_include_route(error):
                    name = Path(frame.including_source).name
                    print(f"  {name}:{frame.line}:{frame.column} -> {frame.requested_path}")


if __name__ == "__main__":
    main()
