"""Write a deep overlay and compare its YAML with its resolved value."""

from pathlib import Path
from tempfile import TemporaryDirectory

from yaml_compose import DeepMerge, Include, dump, load_yaml_file


def main() -> None:
    """Keep the host from defaults and override just the port."""
    with TemporaryDirectory() as directory:
        root = Path(directory)
        dump({"service": {"host": "localhost", "port": 8080}}, root / "defaults.yaml")
        manifest = root / "production.yaml"
        dump({DeepMerge(): Include("defaults.yaml"), "service": {"port": 443}}, manifest)

        print(manifest.read_text(encoding="utf-8"), end="")
        print("Resolved:", load_yaml_file(manifest))


if __name__ == "__main__":
    main()
