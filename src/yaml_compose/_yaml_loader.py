"""Keep caller-selected PyYAML loaders and duplicate-key policy together."""

from __future__ import annotations

from collections.abc import Hashable
from typing import Protocol, TypeVar, cast

from yaml import FullLoader, Loader, MappingNode, Node, SafeLoader, ScalarNode, SequenceNode, UnsafeLoader
from yaml.constructor import ConstructorError

from ._overlays import YamlDict
from .tags import (
    DEEP_MERGE_TAG,
    DELETE_TAG,
    INCLUDE_RAW_TAG,
    INCLUDE_TABLE_TAG,
    INCLUDE_TAG,
    INCLUDE_TEXT_TAG,
    MERGE_KEY,
    MERGE_TAG,
    REPLACE_TAG,
    SPREAD_TAG,
)


class _ObjectConstructor(Protocol):
    def construct_object(self, node: Node, deep: bool = False) -> object: ...


class _LoaderRegistries(Protocol):
    yaml_constructors: dict[Hashable, object]
    yaml_multi_constructors: dict[Hashable, object]
    yaml_implicit_resolvers: dict[Hashable, object]
    yaml_path_resolvers: dict[Hashable, object]


class UniqueKeySafeLoader(SafeLoader):
    """Reject duplicate explicit keys while retaining SafeLoader constructors."""

    @staticmethod
    def _is_merge_key(node: Node) -> bool:
        return isinstance(node, ScalarNode) and node.tag == MERGE_TAG and node.value == MERGE_KEY

    def flatten_mapping(self, node: MappingNode) -> None:
        """Normalize YAML merge keys with earlier sources winning on every PyYAML 6.x."""
        inherited: list[tuple[Node, Node]] = []
        index = 0
        while index < len(node.value):
            key_node, value_node = node.value[index]
            if key_node.tag != MERGE_TAG:
                if key_node.tag == "tag:yaml.org,2002:value":
                    key_node.tag = "tag:yaml.org,2002:str"
                index += 1
                continue

            # Remove the directive before descending into aliases to retain
            # PyYAML's behavior when a mapping refers back to itself.
            del node.value[index]
            sources: list[MappingNode]
            if isinstance(value_node, MappingNode):
                sources = [value_node]
            elif isinstance(value_node, SequenceNode):
                sources = []
                for source in value_node.value:
                    if not isinstance(source, MappingNode):
                        raise ConstructorError(
                            "while constructing a mapping",
                            node.start_mark,
                            f"expected a mapping for merging, but found {source.id}",
                            source.start_mark,
                        )
                    sources.append(source)
            else:
                raise ConstructorError(
                    "while constructing a mapping",
                    node.start_mark,
                    f"expected a mapping or list of mappings for merging, but found {value_node.id}",
                    value_node.start_mark,
                )

            for source in reversed(sources):
                self.flatten_mapping(source)
                inherited.extend(source.value)

        # The constructor overwrites duplicate keys by value, not identity.
        # Put higher-priority sources later, and explicit pairs last.
        if inherited:
            node.value[:0] = inherited

    # opaque-boundary: PyYAML mappings can contain arbitrary hashable keys and values.
    def construct_mapping(self, node: MappingNode, deep: bool = False) -> YamlDict:
        """Map constructed YAML keys to their loaded values after checking for duplicate explicit keys."""
        seen: set[Hashable] = set()
        for key_node, _ in node.value:
            if self._is_merge_key(key_node):
                continue
            construct = cast(_ObjectConstructor, self).construct_object
            key = construct(key_node, False)
            try:
                hash(key)
            except TypeError as exc:
                raise ConstructorError(
                    "while constructing a mapping",
                    node.start_mark,
                    f"found unhashable key {key!r}",
                    key_node.start_mark,
                ) from exc
            if key in seen:
                raise ConstructorError(
                    "while constructing a mapping",
                    node.start_mark,
                    f"found duplicate key {key!r}",
                    key_node.start_mark,
                )
            seen.add(key)
        return super().construct_mapping(node, deep=deep)


def validate_yaml_loader(yaml_loader: object) -> None:
    """Require a supported PyYAML loader class or one of its subclasses."""
    supported_loaders = (SafeLoader, FullLoader, Loader, UnsafeLoader)
    if not isinstance(yaml_loader, type) or not issubclass(yaml_loader, supported_loaders):
        raise TypeError(
            "yaml_loader must be a class derived from a supported PyYAML loader "
            "(yaml.SafeLoader, yaml.FullLoader, yaml.Loader, or yaml.UnsafeLoader)"
        )


def ordinary_loader(yaml_loader: type[object]) -> type[object]:
    """Layer duplicate-key checking over a caller's PyYAML loader class."""
    validate_yaml_loader(yaml_loader)
    if yaml_loader is SafeLoader:
        return UniqueKeySafeLoader
    loader_class = cast(_LoaderRegistries, cast(object, yaml_loader))
    return cast(
        type[object],
        type(
            "UniqueKeyConfiguredLoader",
            (UniqueKeySafeLoader, yaml_loader),
            {
                "yaml_constructors": dict(loader_class.yaml_constructors),
                "yaml_multi_constructors": dict(loader_class.yaml_multi_constructors),
                "yaml_implicit_resolvers": dict(loader_class.yaml_implicit_resolvers),
                "yaml_path_resolvers": dict(loader_class.yaml_path_resolvers),
            },
        ),
    )


_TLoader = TypeVar("_TLoader", bound=SafeLoader)


def configured_include_loader(yaml_loader: type[object], adapter: type[_TLoader]) -> type[_TLoader]:
    """Give the include adapter a caller's constructors without changing global loaders."""
    validate_yaml_loader(yaml_loader)
    if yaml_loader is SafeLoader:
        return adapter
    loader_class = cast(_LoaderRegistries, cast(object, yaml_loader))
    constructors = dict(loader_class.yaml_constructors)
    for tag in (
        DEEP_MERGE_TAG,
        INCLUDE_TAG,
        INCLUDE_TABLE_TAG,
        INCLUDE_RAW_TAG,
        INCLUDE_TEXT_TAG,
        DELETE_TAG,
        REPLACE_TAG,
        SPREAD_TAG,
    ):
        constructors[tag] = adapter.yaml_constructors[tag]
    return cast(
        type[_TLoader],
        type(
            "ConfiguredIncludeLoader",
            (adapter, yaml_loader),
            {
                "yaml_constructors": constructors,
                "yaml_multi_constructors": dict(loader_class.yaml_multi_constructors),
                "yaml_implicit_resolvers": dict(loader_class.yaml_implicit_resolvers),
                "yaml_path_resolvers": dict(loader_class.yaml_path_resolvers),
            },
        ),
    )
