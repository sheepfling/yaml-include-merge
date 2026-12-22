"""Generate and reload a multi-document manifest without changing the checkout."""

from pathlib import Path
from tempfile import TemporaryDirectory

from yaml_compose import Include, dump_all, load_yaml_file_all


def load_example() -> list[object]:
    """Select one event and a list of event names in separate documents."""
    with TemporaryDirectory() as directory:
        root = Path(directory)
        dump_all([{"event": "started"}, {"event": "finished"}], root / "events.yaml")
        manifest = root / "manifest.yaml"
        dump_all(
            [
                {"last": Include("events.yaml", documents="all", json_pointer="/1/event")},
                {"names": Include("events.yaml", documents="all", json_path="$[*].event")},
            ],
            manifest,
        )
        return load_yaml_file_all(manifest)


if __name__ == "__main__":
    print(load_example())
