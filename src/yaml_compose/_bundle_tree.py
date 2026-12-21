"""Record authorized reads and retarget YAML syntax nodes after composition."""

from __future__ import annotations

import posixpath
from pathlib import Path

import yaml
from yaml import MappingNode, Node, ScalarNode, SequenceNode
from yaml.events import ScalarEvent
from yaml.resolver import BaseResolver

from .tags import COMPOSE_LOADER_TAG, DELETE_TAG, INCLUDE_RAW_TAG, INCLUDE_TEXT_TAG, LOADER_DIRECTIVE


class _BundleDumper(yaml.SafeDumper):
    """Keep the bare delete marker distinct from an explicitly empty string."""

    def choose_scalar_style(self) -> str:
        """PyYAML would otherwise emit !delete followed by a quoted payload."""
        if isinstance(self.event, ScalarEvent) and self.event.tag == DELETE_TAG:
            return ""
        return super().choose_scalar_style()

    def write_plain(self, text: str, split: bool = True) -> None:
        """Separate an empty tag from flow commas and braces."""
        if self.flow_level and not text and isinstance(self.event, ScalarEvent) and self.event.tag == DELETE_TAG:
            text = " "
        super().write_plain(text, split)


def _reference(parent: Path, child: Path) -> str:
    name = posixpath.relpath(child.as_posix(), parent.parent.as_posix())
    return name if name.startswith("../") else "./" + name


def _rewrite(node: Node, paths: list[str]) -> None:
    """Change only the reference field, retaining aliases, tags and merge operands."""
    if isinstance(node, ScalarNode):
        node.value = paths[0]
        node.style = "'"
        return
    if isinstance(node, MappingNode):
        names = [ScalarNode(BaseResolver.DEFAULT_SCALAR_TAG, path, style="'") for path in paths]
        for i, (key, _) in enumerate(node.value):
            if key.value == "sources":
                node.value[i] = (key, SequenceNode(BaseResolver.DEFAULT_SEQUENCE_TAG, names))
                return
            if key.value == "path":
                node.value[i] = (key, names[0])
                return
    raise ValueError("cannot rewrite include without a path or sources")


class BundleTree:
    """Collect only the bytes and expressions reached by the normal filesystem loader."""

    def __init__(self, root: Path, content: bytes) -> None:
        """Reserve a stable entry point independent of the original configuration name."""
        self.root = root
        self.content = {root: content}
        self.names: dict[tuple[Path, bool], Path] = {(root, False): Path("main.yaml")}
        self.documents: dict[Path, dict[int, Node]] = {}
        self.edges: dict[Path, dict[int, tuple[Node, list[Path]]]] = {}

    def document(self, source: Path, node: Node) -> None:
        """Retain a single syntax tree for each document of a repeatedly read file."""
        self.documents.setdefault(source, {}).setdefault(node.start_mark.index, node)

    def read(self, parent: Path, site: Node, source: Path, tag: str, content: bytes) -> None:
        """Associate a resolved file with its include site, retaining expansion order."""
        if self.content.setdefault(source, content) != content:
            raise ValueError(f"source changed while bundling: {source}")
        # A YAML file can also be read as opaque bytes, even from itself.
        raw = tag in (INCLUDE_RAW_TAG, INCLUDE_TEXT_TAG)
        key = (source, raw)
        if key not in self.names:
            name = source.name
            if any(ch in '<>:"/\\|?*' or ord(ch) < 32 for ch in name) or name.endswith((" ", ".")):
                raise ValueError(f"nonportable filename: {name!r}")
            # A device name on Windows can be a perfectly ordinary POSIX basename.
            stem = name.partition(".")[0].rstrip().upper()
            if stem in {"CON", "PRN", "AUX", "NUL"} or (stem.startswith(("COM", "LPT")) and stem[3:].isdigit()):
                name = "_" + name
            self.names[key] = Path("files", f"{len(self.names):04d}", name)
        # Repeated loads have fresh nodes. Only the first tree is emitted.
        original, targets = self.edges.setdefault(parent, {}).setdefault(site.start_mark.index, (site, []))
        if original is site:
            targets.append(self.names[key])

    def write(self, directory: Path, *, compose: bool) -> None:
        """Write regular files only, rebuilding YAML that contains include expressions."""
        for (source, raw), name in self.names.items():
            data = self.content[source]
            if not raw and (source in self.edges or (source == self.root and compose)):
                for site, targets in self.edges.get(source, {}).values():
                    _rewrite(site, [_reference(name, target) for target in targets])
                docs = self.documents.get(source, {})
                if docs:
                    body = yaml.serialize_all(  # pyright: ignore[reportUnknownMemberType]
                        list(docs.values()), Dumper=_BundleDumper, explicit_start=True, allow_unicode=True
                    )
                    data = f"%{LOADER_DIRECTIVE} {COMPOSE_LOADER_TAG}\n{body}".encode()
            target = directory / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
