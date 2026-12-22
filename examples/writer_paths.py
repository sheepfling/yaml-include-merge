"""Compare three spellings of one include and reload each manifest."""

from pathlib import Path
from tempfile import TemporaryDirectory

from yaml_compose import Include, WriterPathMode, dump, load_yaml_file


def main() -> None:
    """Write beside the source for preserve and in a subdirectory for conversion."""
    with TemporaryDirectory() as directory:
        root = Path(directory).resolve()
        build = root / "build"
        build.mkdir()
        dump({"port": 8080}, root / "defaults.yaml")
        manifest = {"service": Include("defaults.yaml")}

        modes: tuple[WriterPathMode, ...] = ("preserve", "relative", "absolute")
        for mode in modes:
            # Preserve leaves the path unchanged, so keep this file beside defaults.
            destination = root if mode == "preserve" else build
            path = destination / f"{mode}.yaml"
            dump(manifest, path, path_mode=mode, source_root=root)
            print(mode)
            print(path.read_text(encoding="utf-8"), end="")
            # The reader must be allowed to reach the parent of build/.
            print("Resolved:", load_yaml_file(path, allowed_roots=[root]))


if __name__ == "__main__":
    main()
