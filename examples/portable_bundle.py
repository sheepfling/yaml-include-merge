"""Move folder and ZIP bundles, then read them without the original files."""

from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from yaml_compose import Include, bundle, dump, load_yaml_file


def main() -> None:
    """Copy a nested include tree and verify both copies after relocation."""
    with TemporaryDirectory() as directory:
        delivery = Path(directory)
        with TemporaryDirectory() as source:
            root = Path(source)
            dump({"port": 443}, root / "settings.yaml")
            dump({"api": Include("settings.yaml")}, root / "services.yaml")
            manifest = root / "main.yaml"
            dump({"services": Include("services.yaml")}, manifest)
            expected = load_yaml_file(manifest)

            # Bundles contain complete source files. Check for secrets before sharing.
            entry = bundle(manifest, root / "site")
            archive = bundle(manifest, root / "site.zip")
            entry.parent.rename(delivery / "folder")
            archive.rename(delivery / "site.zip")

        # The source directory is gone. Extract only the ZIP we just created.
        with ZipFile(delivery / "site.zip") as packaged:
            packaged.extractall(delivery / "extracted")
        for name in ("folder", "extracted"):
            actual = load_yaml_file(delivery / name / "main.yaml")
            if actual != expected:
                raise ValueError(f"{name} changed the configuration")
            print(name, actual)


if __name__ == "__main__":
    main()
