"""Deep read-only views of parsed data (TOML rules, property lists), so a frozen model is
frozen all the way down and no check can change what later checks see."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from types import MappingProxyType
from typing import Any, TypeGuard

# The most values one frozen document may hold, counting a shared value once per place it
# appears. A binary property list can share one array between many parents, so a 200-byte file
# can describe a tree with 2**40 values; past this budget it is refused rather than walked.
MAX_NODES = 1_000_000


def freeze(value: Any, max_nodes: int = MAX_NODES) -> Any:
    """dicts become read-only mappings and lists become tuples, recursively. A value shared by
    several parents is frozen once and stays shared. More than `max_nodes` values (as a tree)
    or a container holding itself is a ValueError."""
    done: dict[int, tuple[Any, int]] = {}  # id of a container -> (frozen copy, tree size)
    active: set[int] = set()  # containers being frozen right now, to catch cycles
    total = 0

    def walk(v: Any) -> tuple[Any, int]:
        nonlocal total
        if not isinstance(v, Mapping | list | tuple):
            size = 1
            frozen: Any = v
        elif id(v) in done:
            frozen, size = done[id(v)]
        else:
            if id(v) in active:
                raise ValueError("a container holds itself")
            active.add(id(v))
            size = 1
            if isinstance(v, Mapping):
                items = {}
                for k, item in v.items():
                    items[k], n = walk(item)
                    size += n
                frozen = MappingProxyType(items)
            else:
                parts = []
                for item in v:
                    part, n = walk(item)
                    parts.append(part)
                    size += n
                frozen = tuple(parts)
            active.discard(id(v))
            done[id(v)] = (frozen, size)
            total += 1  # the container itself; its children were counted as they were walked
            if total > max_nodes:
                raise ValueError(f"more than {max_nodes} values")
            return frozen, size
        total += size
        if total > max_nodes:
            raise ValueError(f"more than {max_nodes} values")
        return frozen, size

    return walk(value)[0]


def is_array(value: object) -> TypeGuard[Sequence[Any]]:
    """A property-list or TOML array, once frozen (a tuple) or not (a list)."""
    return isinstance(value, list | tuple)
