"""Every privacy manifest must be a valid property list, and every declared category must
use approved reason codes (App Store Connect rejects invalid manifests, ITMS-91056)."""

from __future__ import annotations

from typing import Any

from storeready.core import CheckInfo, Context, Evidence, Finding, Level, Platform
from storeready.ios.model import IosApp, PrivacyManifest

TOP_LEVEL = {
    "NSPrivacyTracking": bool,
    "NSPrivacyTrackingDomains": list,
    "NSPrivacyCollectedDataTypes": list,
    "NSPrivacyAccessedAPITypes": list,
}


class PrivacyReasons:
    info = CheckInfo(
        id="privacy-reasons",
        platform=Platform.IOS,
        title="Privacy manifests are valid and use approved reasons",
        rules=("ios.privacy",),
    )

    def run(self, app: IosApp, ctx: Context) -> list[Finding]:
        rule = ctx.rule("ios.privacy")
        approved: dict[str, list[str]] = rule["reasons"]
        findings: list[Finding] = []
        manifests = [m for b in app.bundles for m in b.manifests]
        for manifest in manifests:
            for problem in _problems(manifest, approved):
                findings.append(
                    Finding(
                        self.info.id,
                        Level.BLOCKER,
                        subject=f"{manifest.path}:{problem[0]}",
                        title=f"{manifest.path}: {problem[1]}",
                        detail="App Store Connect rejects apps whose privacy manifests are "
                        "invalid (ITMS-91056).",
                        evidence=(Evidence("manifest", problem[1], manifest.path),),
                        fix=problem[2],
                        source=rule["reasons_source"],
                    )
                )
        if findings:
            return findings
        count = len(manifests)
        return [
            Finding(
                self.info.id,
                Level.OK,
                "app",
                f"{count} privacy manifest{'s' if count != 1 else ''} valid."
                if count
                else "No privacy manifests to validate.",
                source=rule["reasons_source"],
            )
        ]


def _problems(m: PrivacyManifest, approved: dict[str, list[str]]) -> list[tuple[str, str, str]]:
    """(stable key, what is wrong, how to fix it) for each problem in one manifest."""
    if m.content is None:
        return [
            (
                "unreadable",
                f"not a readable property list ({m.error})",
                "Recreate it from Xcode's App Privacy file template.",
            )
        ]
    found: list[tuple[str, str, str]] = []
    for key, kind in TOP_LEVEL.items():
        if key in m.content and not isinstance(m.content[key], kind):
            found.append(
                (
                    key,
                    f"{key} must be a {kind.__name__}, not {type(m.content[key]).__name__}",
                    f"Make {key} a {kind.__name__}.",
                )
            )
    entries: Any = m.content.get("NSPrivacyAccessedAPITypes") or []
    if not isinstance(entries, list):
        return found
    for i, entry in enumerate(entries):
        if not isinstance(entry, dict):
            found.append((f"entry{i}", f"API entry {i} is not a dictionary", "Fix the entry."))
            continue
        category = entry.get("NSPrivacyAccessedAPIType")
        reasons = entry.get("NSPrivacyAccessedAPITypeReasons")
        if category not in approved:
            found.append(
                (
                    f"type:{category}",
                    f"unknown API category {category!r}",
                    "Use one of Apple's NSPrivacyAccessedAPIType values.",
                )
            )
            continue
        short = str(category).removeprefix("NSPrivacyAccessedAPICategory")
        if not isinstance(reasons, list) or not reasons:
            found.append(
                (
                    f"{short}:none",
                    f"{short} has no reasons",
                    f"Add an approved reason: {', '.join(approved[category])}.",
                )
            )
            continue
        for reason in reasons:
            if reason not in approved[category]:
                found.append(
                    (
                        f"{short}:{reason}",
                        f"{short} reason {reason!r} isn't approved",
                        f"Use one of {', '.join(approved[category])}.",
                    )
                )
    return found
