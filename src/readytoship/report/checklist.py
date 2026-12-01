"""The manual review checklist as text, Markdown (a `- [ ]` list for a pull request or release)
or JSON. These are the items readytoship can't check from a build."""

from __future__ import annotations

import json
import textwrap
from collections.abc import Iterator, Sequence
from typing import Any

from readytoship import __version__
from readytoship.core import STORES, ChecklistItem

WIDTH = 100
_INTRO = (
    "readytoship checks what a build shows. App review also looks at these, which no build "
    "can show: verify them by hand before you submit."
)


def _by_store(items: Sequence[ChecklistItem]) -> Iterator[tuple[str, list[ChecklistItem]]]:
    for store, name in STORES.items():
        group = [i for i in items if i.store == store]
        if group:
            yield name, group


def text(items: Sequence[ChecklistItem]) -> str:
    lines = textwrap.wrap(_INTRO, WIDTH) + [""]
    for name, group in _by_store(items):
        lines += [f"{name} ({len(group)})", ""]
        for item in group:
            lines.append(f"[ ] {item.title}")
            lines += textwrap.wrap(
                item.sentence,
                WIDTH,
                initial_indent="    ",
                subsequent_indent="    ",
                break_on_hyphens=False,
            )
            if item.hint:
                lines += textwrap.wrap(
                    f"readytoship helps: {item.hint}",
                    WIDTH,
                    initial_indent="    ",
                    subsequent_indent="    ",
                    break_on_hyphens=False,
                )
            lines += [f"    Source: {item.ref}", f"    {item.source}"]
            lines.append("")
    return "\n".join(lines)


def markdown(items: Sequence[ChecklistItem]) -> str:
    lines = [_INTRO, ""]
    for name, group in _by_store(items):
        lines += [f"### {name}", ""]
        for item in group:
            line = f"- [ ] **{item.title}**: {item.sentence} ([{item.ref}]({item.source}))"
            if item.hint:
                line += f" readytoship helps: {item.hint}"
            lines.append(line)
        lines.append("")
    return "\n".join(lines)


def to_dict(items: Sequence[ChecklistItem]) -> dict[str, Any]:
    return {
        "tool": {"name": "readytoship", "version": __version__},
        "items": [
            {
                "id": i.id,
                "store": i.store,
                "title": i.title,
                "when": i.when or None,
                "check": i.check,
                "ref": i.ref,
                "source": i.source,
                "checked": i.checked.isoformat(),
                "checks": list(i.checks),
                "hint": i.hint or None,
            }
            for i in items
        ],
    }


def json_text(items: Sequence[ChecklistItem]) -> str:
    return json.dumps(to_dict(items), indent=2) + "\n"
