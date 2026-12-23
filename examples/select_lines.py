"""Select two lines and customize the read limit for one load."""

from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory

from yaml_compose import IncludeText, LineRange, dump, get_default_include_limits, load_yaml_file


def main() -> None:
    """Read lines two through three using a private copy of the active limits."""
    with TemporaryDirectory() as directory:
        root = Path(directory)
        (root / "notes.txt").write_text("Title\nRed\nBlue\nFooter\n", encoding="utf-8", newline="\n")
        manifest = root / "colors.yaml"
        colors = IncludeText("notes.txt", lines=LineRange(start=2, end=3))
        dump({"colors": colors}, manifest)

        limits = replace(get_default_include_limits(), max_include_files=1)
        print(load_yaml_file(manifest, include_limits=limits))


if __name__ == "__main__":
    main()
