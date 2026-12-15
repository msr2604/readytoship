"""Draws the two result charts from matrix.json.   python charts.py matrix.json OUT_DIR"""

import json
import sys
from html import escape


def fig(path, title, cols, rows, split, note):
    X0 = 272
    CW = (720 - X0 - 16) / len(cols)
    RH, TOP = 27, 86
    H = TOP + len(rows) * RH + 26 + 40 + 18 * len(note)
    names = [c.replace("ready-|toship", "readytoship").replace("|", "") for c in cols]
    aria = (
        title.split("  ")[1].capitalize().replace("android", "Android").replace(", ios", ", iOS")
        + ". "
        + " ".join(
            f"{n}: reported by {', '.join(a for a, v in zip(names, vs) if v == 'found') or 'none'}"
            + (
                f"; missed by {', '.join(a for a, v in zip(names, vs) if v == 'missed')}"
                if "missed" in vs
                else ""
            )
            + "."
            for n, vs in rows
        )
    )
    o = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 720 {H}" role="img" aria-label="{escape(aria)}">',
        '<style>text{font-family:"Source Serif 4",Georgia,serif;fill:#1A1A1A;font-size:14px}.m{font-family:"JetBrains Mono",Menlo,monospace;font-size:11px}.mu{fill:#5F5B53;font-size:12.5px}.h{font-size:13px;font-family:"JetBrains Mono",Menlo,monospace;fill:#5F5B53;letter-spacing:.5px}</style>',
        f'<rect width="720" height="{H}" fill="#FBF9F4"/><text x="24" y="30" class="h">{escape(title)}</text>',
    ]
    for i, c in enumerate(cols):
        x = X0 + CW * i + CW / 2
        parts = c.split("|")
        for j, p in enumerate(parts):
            o.append(
                f'<text x="{x:.0f}" y="{TOP - 24 + 13 * j - (6 if len(parts) > 1 else 0)}" text-anchor="middle" class="m">{p}</text>'
            )
    y = TOP
    for r, (name, vals) in enumerate(rows):
        if r == split:
            o.append(
                f'<line x1="24" y1="{y + 4}" x2="696" y2="{y + 4}" stroke="#5F5B53" stroke-dasharray="3 3"/><text x="24" y="{y + 20}" class="mu">Outside readytoship\'s own rules</text>'
            )
            y += 26
        else:
            o.append(f'<line x1="24" y1="{y}" x2="696" y2="{y}" stroke="#E4DFD4"/>')
        o.append(f'<text x="24" y="{y + 18}">{escape(name)}</text>')
        for i, v in enumerate(vals):
            x = X0 + CW * i + CW / 2
            cy = y + RH / 2
            o.append(
                {
                    "found": f'<circle cx="{x:.0f}" cy="{cy}" r="6.5" fill="#1A1A1A"/>',
                    "missed": f'<path d="M{x - 5:.0f} {cy - 5}l10 10m0 -10l-10 10" stroke="#C8452F" stroke-width="2.4" fill="none"/>',
                }.get(v, f'<path d="M{x - 4:.0f} {cy}h8" stroke="#B9B3A6" stroke-width="1.6"/>')
            )
        y += RH
    y += 8
    items = [
        ("found", "reported it", 102),
        ("missed", "claims the check, missed it", 184),
        ("-", "no claim to check this on a build", 0),
    ]
    mark = {
        "found": '<circle cx="{x}" cy="{y}" r="6" fill="#1A1A1A"/>',
        "missed": '<path d="M{a} {b}l10 10m0 -10l-10 10" stroke="#C8452F" stroke-width="2.4"/>',
        "-": '<path d="M{a} {y}h8" stroke="#B9B3A6" stroke-width="1.6"/>',
    }
    x = 31
    for k, label, w in items:
        if k == "missed" and not any("missed" in vs for _, vs in rows):
            continue
        o.append(
            mark[k].format(x=x, y=y + 14, a=x - 5, b=y + 9)
            + f'<text x="{x + 13}" y="{y + 18}" class="mu">{label}</text>'
        )
        x += w
    for k, n in enumerate(note):
        o.append(f'<text x="24" y="{y + 38 + 18 * k}" class="mu">{escape(n)}</text>')
    open(path, "w").write("\n".join(o) + "</svg>\n")
    return aria, H


if __name__ == "__main__":
    m = json.load(open(sys.argv[1]))
    D = sys.argv[2] + "/"
    for k, f, t, s, n in (
        (
            "android",
            "fig1-android.svg",
            "FIG. 1  TWELVE PLANTED PROBLEMS, ANDROID",
            10,
            [
                "The first ten rows are readytoship's own rules, so its column was expected to be full."
            ],
        ),
        (
            "ios",
            "fig2-ios.svg",
            "FIG. 2  ELEVEN PLANTED PROBLEMS, iOS",
            9,
            [
                "The first nine rows are readytoship's own rules.",
                "Greenlight's launch-screen and framework warnings also appear on valid apps; see the text.",
            ],
        ),
    ):
        a, h = fig(D + f, t, m[k]["tools"], m[k]["rows"], s, n)
        print(f, h, a, sep="\t")
