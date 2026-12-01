"""Deep read-only views of parsed data (TOML rules, property lists), so a frozen model is
frozen all the way down and no check can change what later checks see."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from types import MappingProxyType
from typing import Any, TypeGuard


def freeze(value: Any) -> Any:
    """dicts become read-only mappings and lists become tuples, recursively."""
    if isinstance(value, Mapping):
        return MappingProxyType({k: freeze(v) for k, v in value.items()})
    if isinstance(value, list | tuple):
        return tuple(freeze(v) for v in value)
    return value


def is_array(value: object) -> TypeGuard[Sequence[Any]]:
    """A property-list or TOML array, once frozen (a tuple) or not (a list)."""
    return isinstance(value, list | tuple)
