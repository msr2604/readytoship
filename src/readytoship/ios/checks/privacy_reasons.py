"""Every privacy manifest must be valid: App Store Connect rejects invalid ones (ITMS-91056).
The rules are Apple's TN3181: key types, approved reason codes per category, and the tracking
combinations.

Not every rule in TN3181 is enforced the same way. Unreadable files, wrong types, unknown
categories and unapproved reasons are blockers, and so is "--" inside an XML comment: plutil
accepts it, but App Store Connect refused ServerBox 1.0.1574 for it (ITMS-91056,
github.com/lollipopkit/ServerBox/pull/1411). Popular SDKs inside App Store apps ship empty
NSPrivacyAccessedAPITypes arrays (seen in Mattermost 2.46: Starscream, SwiftyJSON,
SQLite.swift), so the structural rules are notes. The two tracking combinations TN3181 calls
invalid (NSPrivacyTracking YES with no domains, NO with domains) are blockers: App Store Connect
refuses them as invalid tracking information (ITMS-91064), for example AEKHub build 40 in
November 2026 (github.com/vagnt/aekhub-ios/commit/666dacc) and XCGLogger's manifest in 2024
(github.com/DaveWoodCom/XCGLogger/issues/339). An unknown top-level key and a collected-data
entry that isn't a dictionary are notes too: TN3181 calls "invalid keys or values" invalid, but
readytoship has no upload that shows App Store Connect refusing them.
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from readytoship.core import (
    UNCHECKED,
    CheckDoc,
    CheckInfo,
    Context,
    Evidence,
    Finding,
    Level,
    Platform,
    is_array,
)
from readytoship.ios.model import IosApp, PrivacyManifest

PREFIX = "NSPrivacyAccessedAPICategory"
DOCUMENTED_ONLY = "Apple's TN3181 lists this as invalid, but accepted App Store apps contain it."
UNCONFIRMED = (
    "Apple's TN3181 says a privacy manifest with invalid keys or values is invalid "
    "(ITMS-91056). readytoship hasn't confirmed that App Store Connect refuses this one."
)
# The keys Apple documents for the top level of a privacy manifest.
TOP_LEVEL = (
    "NSPrivacyTracking",
    "NSPrivacyTrackingDomains",
    "NSPrivacyCollectedDataTypes",
    "NSPrivacyAccessedAPITypes",
)
TRACKING = "ITMS-91064"
MAX_SHOWN = 64  # characters of a manifest's own text shown in a finding


DOC = CheckDoc(
    reads=("Privacy manifests",),
    what="Validates every privacy manifest in the app: that it is a readable property list, that "
    "its top-level keys are Apple's four and have the right types, that its categories exist, "
    "and that every reason code is one Apple approves for its category.",
    why="App Store Connect rejects apps with invalid privacy manifests (ITMS-91056), and "
    "refuses a manifest whose `NSPrivacyTracking` is YES with no tracking domains, or NO with "
    "some, as invalid tracking information (ITMS-91064).",
    fix="Correct the file using Apple's reason codes, then check it with `plutil -lint`.",
    example="""BLOCKER: the store refuses it now

  PrivacyInfo.xcprivacy: UserDefaults reason 'C617.1' isn't approved  [privacy-reasons]""",
    limitations=(
        "Some rules in Apple's TN3181 are broken by accepted App Store apps, such as an empty "
        "`NSPrivacyAccessedAPITypes` array and a tracking domain with a path. Those are "
        "reported as notes.",
        "The entries of `NSPrivacyCollectedDataTypes` are only checked to be dictionaries; the "
        "keys and values inside them are not validated.",
    ),
    since="0.2.0",
)


@dataclass(frozen=True)
class Problem:
    key: str  # stable within the manifest, used for the finding's subject
    what: str
    fix: str
    enforced: bool = True  # False: documented by Apple but seen in accepted apps
    detail: str = DOCUMENTED_ONLY  # why a problem that isn't enforced is still reported
    code: str = "ITMS-91056"  # the upload error App Store Connect gives for an enforced one
    tags: tuple[str, ...] = ()


class PrivacyReasons:
    info = CheckInfo(
        id="privacy-reasons",
        platform=Platform.IOS,
        title="Privacy manifests are valid and use approved reasons",
        rules=("ios.privacy",),
        doc=DOC,
    )

    def run(self, app: IosApp, ctx: Context) -> list[Finding]:
        rule = ctx.rule("ios.privacy")
        approved: Mapping[str, Sequence[str]] = rule["reasons"]
        source: str = rule["reasons_source"]
        manifests = [m for b in app.bundles for m in b.manifests]
        findings = [
            _finding(self.info.id, m, p, source)
            for m in manifests
            for p in _unique(problems(m, approved))
        ]
        if findings:
            return findings
        n = len(manifests)
        title = (
            f"{n} privacy manifest{'s' if n != 1 else ''} valid." if n else "No privacy manifests."
        )
        return [Finding(self.info.id, Level.OK, "app", title, source=source)]


def _finding(check: str, m: PrivacyManifest, p: Problem, source: str) -> Finding:
    return Finding(
        check,
        Level.BLOCKER if p.enforced else Level.NOTE,
        subject=f"{m.path}:{p.key}",
        title=f"{m.path}: {p.what}",
        detail=(
            "App Store Connect refuses uploads whose privacy manifest has invalid tracking "
            "information (ITMS-91064)."
            if p.code == TRACKING
            else "App Store Connect rejects apps whose privacy manifests are invalid (ITMS-91056)."
        )
        if p.enforced
        else p.detail,
        evidence=(Evidence("manifest", p.what, m.path),),
        fix=p.fix,
        source=source,
        tags=p.tags,
    )


def _unique(found: Iterator[Problem]) -> list[Problem]:
    """One finding per problem: a manifest can repeat a broken entry."""
    return list({p.key: p for p in found}.values())


def problems(m: PrivacyManifest, approved: Mapping[str, Sequence[str]]) -> Iterator[Problem]:
    if m.content is None and m.unknown_format:
        yield Problem(
            "unreadable",
            "couldn't read this property list format",
            "Check it with `plutil -lint`, and convert it with `plutil -convert xml1`.",
            enforced=False,
            detail="It looks like the old text format, which Apple's tools also read, so it may "
            "be fine, but the reasons in it weren't checked.",
            tags=(UNCHECKED,),
        )
        return
    if m.content is None:
        yield Problem(
            "unreadable",
            f"not a readable property list ({m.error})",
            "Recreate it from Xcode's App Privacy file template; check it with `plutil -lint`.",
        )
        return
    if m.comment_dashes:
        yield Problem(
            "comment-dashes",
            'an XML comment contains "--"',
            'Remove "--" from the comments (or remove the comments); `xmllint --noout` finds it, '
            "`plutil -lint` doesn't.",
        )
    for key in m.content:
        if key not in TOP_LEVEL:
            shown = _shown(key)
            yield Problem(
                f"key:{shown}",
                f"unknown key {shown!r}",
                f"Remove it or correct its spelling: the top-level keys are {', '.join(TOP_LEVEL)}.",
                enforced=False,
                detail=UNCONFIRMED,
            )
    yield from _tracking(m.content)
    yield from _api_types(m.content, approved)
    collected = m.content.get("NSPrivacyCollectedDataTypes")
    if collected is not None and not is_array(collected):
        yield Problem(
            "NSPrivacyCollectedDataTypes",
            "NSPrivacyCollectedDataTypes must be an array",
            "Make it an array of dictionaries.",
        )
    elif collected:
        bad = [i for i, entry in enumerate(collected) if not isinstance(entry, Mapping)]
        if bad:
            more = f" (and {len(bad) - 1} more)" if len(bad) > 1 else ""
            yield Problem(
                "NSPrivacyCollectedDataTypes:entries",
                f"NSPrivacyCollectedDataTypes entry {bad[0] + 1} is not a dictionary{more}",
                "Make every entry a dictionary.",
                enforced=False,
                detail=UNCONFIRMED,
            )


def _shown(value: object) -> str:
    """A value from the manifest as a finding shows it: text cut short, anything else named by
    its type. A crafted value can be megabytes long once it is turned into text."""
    if not isinstance(value, str):
        return type(value).__name__
    return value if len(value) <= MAX_SHOWN else value[:MAX_SHOWN] + "…"


def _tracking(c: Mapping[str, Any]) -> Iterator[Problem]:
    tracking = c.get("NSPrivacyTracking")
    domains = c.get("NSPrivacyTrackingDomains")
    if tracking is not None and not isinstance(tracking, bool):
        yield Problem(
            "NSPrivacyTracking", "NSPrivacyTracking must be a Boolean", "Set it to YES or NO."
        )
    if domains is not None:
        if not is_array(domains) or not all(isinstance(d, str) for d in domains):
            yield Problem(
                "NSPrivacyTrackingDomains",
                "NSPrivacyTrackingDomains must be an array of strings",
                "List host names only.",
            )
            return
        for d in domains:
            if "/" in d or "?" in d:
                shown = _shown(d)
                yield Problem(
                    f"domain:{shown}",
                    f"tracking domain {shown!r} has a path, query or trailing slash",
                    "Use the host name only, e.g. ads.example.com.",
                    enforced=False,
                )
    has_domains = is_array(domains) and len(domains) > 0
    if tracking is True and not has_domains:
        yield Problem(
            "tracking-without-domains",
            "NSPrivacyTracking is YES but no tracking domains are listed",
            "List the domains used for tracking, or set NSPrivacyTracking to NO if the app or "
            "SDK doesn't track.",
            code=TRACKING,
        )
    if tracking is False and has_domains:
        yield Problem(
            "domains-without-tracking",
            "tracking domains are listed but NSPrivacyTracking is NO",
            "Set NSPrivacyTracking to YES or remove the domains.",
            code=TRACKING,
        )


def _api_types(c: Mapping[str, Any], approved: Mapping[str, Sequence[str]]) -> Iterator[Problem]:
    entries = c.get("NSPrivacyAccessedAPITypes")
    if entries is None:
        return
    if not is_array(entries):
        yield Problem(
            "NSPrivacyAccessedAPITypes",
            "NSPrivacyAccessedAPITypes must be an array of dictionaries",
            "Fix its type.",
        )
        return
    if not entries:
        yield Problem(
            "NSPrivacyAccessedAPITypes:empty",
            "NSPrivacyAccessedAPITypes is empty",
            "Remove the empty array.",
            enforced=False,
        )
    for i, entry in enumerate(entries):
        if not isinstance(entry, Mapping):
            yield Problem(f"entry{i}", f"API entry {i + 1} is not a dictionary", "Fix the entry.")
            continue
        category = entry.get("NSPrivacyAccessedAPIType")
        if category is None:
            yield Problem(
                f"entry{i}:no-type",
                f"API entry {i + 1} has no API category (NSPrivacyAccessedAPIType)",
                "Give each entry an NSPrivacyAccessedAPIType, or remove the empty entry.",
            )
            continue
        if not isinstance(category, str):
            yield Problem(
                f"entry{i}:type",
                f"API entry {i + 1} has an API category that is a {type(category).__name__}, "
                "not text",
                "Use one of Apple's NSPrivacyAccessedAPIType values.",
            )
            continue
        if category not in approved:
            shown = _shown(category)
            yield Problem(
                f"type:{shown}",
                f"unknown API category {shown!r}",
                "Use one of Apple's NSPrivacyAccessedAPIType values.",
            )
            continue
        short = category.removeprefix(PREFIX)
        codes = approved[category]
        reasons = entry.get("NSPrivacyAccessedAPITypeReasons")
        if not is_array(reasons) or not reasons:
            yield Problem(
                f"{short}:none",
                f"{short} has no reasons",
                f"Add an approved reason: {', '.join(codes)}.",
            )
            continue
        for reason in reasons:
            if not isinstance(reason, str) or reason not in codes:
                shown = _shown(reason)
                yield Problem(
                    f"{short}:{shown}",
                    f"{short} reason {shown!r} isn't approved",
                    f"Use one of {', '.join(codes)}.",
                )
