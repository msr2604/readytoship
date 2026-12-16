"""Draws a readytoship text report as an SVG terminal window, for the README.

    readytoship check app.apk | python scripts/render_report_svg.py "readytoship check app.apk" x

The first argument is the command shown on the prompt line. No dependencies: the SVG is plain
monospace text, so GitHub renders it and the text stays selectable.
"""

from __future__ import annotations

import sys
from html import escape
from pathlib import Path

CHAR_W = 8.4  # width of one character at FONT_SIZE in a typical monospace font
LINE_H = 19
FONT_SIZE = 14
PAD = 16
TOP = 36  # the title bar

BG = "#0d1117"
FG = "#c9d1d9"
DIM = "#8b949e"
FIX = "#7ee787"
RED, YELLOW, CYAN, BLUE, GREEN = "#ff7b72", "#e3b341", "#76e3ea", "#79c0ff", "#56d364"
COLOURS = {
    "NOT READY": RED,
    "INCOMPLETE": RED,
    "BLOCKER": RED,
    "FAILED": RED,
    "NO NEW BLOCKERS": YELLOW,
    "NO BLOCKERS": YELLOW,
    "NOT CHECKED": YELLOW,
    "DUE": YELLOW,
    "BREAKS": CYAN,
    "NOTE": BLUE,
    "PASSED": GREEN,
}


def _line(line: str, y: float, in_fix: bool) -> str:
    # Indent by position, not spaces: not every SVG renderer keeps leading whitespace.
    text = line.lstrip(" ")
    x = round(PAD + (len(line) - len(text)) * CHAR_W, 1)
    indented = len(line) - len(text) >= 4
    for mark, colour in COLOURS.items():
        if line.startswith(f"{mark}:"):
            rest = escape(text[len(mark) :])
            return (
                f'<text x="{x}" y="{y}"><tspan fill="{colour}" font-weight="bold">{escape(mark)}'
                f"</tspan>{rest}</text>"
            )
    if text.startswith("$ "):
        command = escape(text[2:])
        return f'<text x="{x}" y="{y}" fill="{DIM}">$ <tspan fill="{FG}">{command}</tspan></text>'
    if text.startswith("Fix") or (in_fix and indented):  # a fix and its wrapped lines
        fill = FIX
    elif indented:  # explanation under a finding
        fill = DIM
    else:
        fill = FG
    return f'<text x="{x}" y="{y}" fill="{fill}">{escape(text)}</text>'


def render(command: str, report: str) -> str:
    lines = [f"$ {command}", *report.rstrip("\n").splitlines()]
    cols = max(len(line) for line in lines)
    width = round(PAD * 2 + cols * CHAR_W)
    height = TOP + PAD + len(lines) * LINE_H
    rows, in_fix = [], False
    for i, line in enumerate(lines):
        in_fix = line.lstrip(" ").startswith("Fix") or (in_fix and line.startswith(" " * 4))
        rows.append(_line(line, TOP + PAD + i * LINE_H, in_fix))
    body = "\n".join(rows)
    dots = "".join(
        f'<circle cx="{20 + i * 20}" cy="18" r="6" fill="{c}"/>'
        for i, c in enumerate(("#ff5f57", "#febc2e", "#28c840"))
    )
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
        f'viewBox="0 0 {width} {height}" role="img" aria-label="{escape(command)}">\n'
        f'<rect width="100%" height="100%" rx="8" fill="{BG}"/>\n{dots}\n'
        f'<g font-family="ui-monospace, SFMono-Regular, Menlo, Consolas, monospace" '
        f'font-size="{FONT_SIZE}" fill="{FG}" style="white-space:pre" xml:space="preserve">\n'
        f"{body}\n</g>\n</svg>\n"
    )


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print(__doc__, file=sys.stderr)
        return 2
    command, out = argv
    Path(out).write_text(render(command, sys.stdin.read()), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
