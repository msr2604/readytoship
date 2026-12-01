"""Reads App Store Connect emails (ITMS codes) and turns them into outcomes for the findings of
the app's last run: what storeready predicted and the store confirmed is *right*; what the
store flagged and storeready did not is a *miss*.

The wording handled here was checked against 17 real emails quoted in public GitHub issues
(2020–2026). Each issue starts "ITMS-<code>: <title> - " and runs to the next one; a bare code
mentioned elsewhere (a subject line, a note) is ignored, and an issue whose details can't be
read yields nothing rather than a guess. Codes storeready has no check for are listed.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from storeready.learn.ledger import RunFinding

# "ITMS-91061: Missing privacy manifest - Your app...". Real emails also use "-Your", an en
# dash, and a no-break space before the dash, so allow all of them; a bare title is no issue.
_ISSUE = re.compile(r"ITMS-(\d{5}): [^\n]+?\s[-–—]\s?")
_CATEGORY = re.compile(r"NSPrivacyAccessedAPICategory(\w+)")
_USAGE_KEY = re.compile(r"\b(NS\w+UsageDescription)\b")
_QUOTED = re.compile(r"[“\"]([^”\"]+?)[”\"]")
_SDK = re.compile(r"which includes (.+?), an SDK")
_BUNDLE = re.compile(r"for the [“\"]([^”\"]+?)[”\"] bundle")

# ITMS code -> the check whose findings it confirms.
CHECKS = {
    "91053": "privacy-manifest",  # Missing API declaration
    "90683": "usage-descriptions",  # Missing purpose string in Info.plist
    "91056": "privacy-reasons",  # Invalid privacy manifest
    "91061": "sdk-manifests",  # Missing privacy manifest (listed SDK)
}


@dataclass(frozen=True)
class StoreIssue:
    code: str
    check: str
    key: str  # compared with finding subjects; see _keys for each code's form
    text: str  # the issue as written


@dataclass(frozen=True)
class Parsed:
    issues: list[StoreIssue]
    unknown: list[str]  # codes storeready has no check for
    unreadable: list[str]  # known codes whose details couldn't be read


def parse(text: str) -> Parsed:
    issues: list[StoreIssue] = []
    unknown: set[str] = set()
    unreadable: list[str] = []
    starts = list(_ISSUE.finditer(text))
    for i, m in enumerate(starts):
        end = starts[i + 1].start() if i + 1 < len(starts) else len(text)
        body, code = text[m.start() : end], m.group(1)
        check = CHECKS.get(code)
        if check is None:
            unknown.add(code)
            continue
        keys = _keys(code, body)
        if not keys:
            unreadable.append(code)
        issues.extend(StoreIssue(code, check, key, body.strip()) for key in keys)
    return Parsed(issues, sorted(unknown), unreadable)


def _keys(code: str, body: str) -> list[str]:
    """91053: '<bundle>:<Category>'; 90683: '<KeyName>' (or '<X.appex>:<KeyName>');
    91061: 'sdk:<Name>'; 91056: the manifest's path."""
    if code == "91053":
        bundle = _bundle_of(body)
        return [f"{bundle}:{c}" for c in dict.fromkeys(_CATEGORY.findall(body))]
    if code == "90683":
        target = _BUNDLE.search(body)
        prefix = f"{target.group(1)}:" if target and target.group(1).endswith(".appex") else ""
        return [prefix + key for key in dict.fromkeys(_USAGE_KEY.findall(body))]
    if code == "91061":
        named = _SDK.search(body)
        if named:
            return [f"sdk:{named.group(1).strip()}"]
        paths = [q for q in _QUOTED.findall(body) if ".framework/" in q]
        return [f"sdk:{p.split('/')[-1]}" for p in paths]
    if code == "91056":
        return [q for q in _QUOTED.findall(body) if q.endswith(".xcprivacy")]
    return []


def _bundle_of(body: str) -> str:
    """'the app', 'Frameworks/X.framework' or 'PlugIns/X.appex' from the quoted binary."""
    for quoted in _QUOTED.findall(body):
        if ".framework/" in quoted or ".appex/" in quoted:
            return str(quoted).rsplit("/", 1)[0]
    return "the app"  # the app's own executable is quoted without a path


@dataclass(frozen=True)
class Match:
    right: list[RunFinding]  # predicted and confirmed
    missed: list[StoreIssue]  # flagged by the store, not predicted


def match(issues: list[StoreIssue], findings: list[RunFinding]) -> Match:
    right: dict[str, RunFinding] = {}
    missed = []
    for issue in issues:
        candidates = [f for f in findings if f.check == issue.check]
        if issue.check == "privacy-manifest":
            hits = _privacy_hits(issue, candidates)
        else:
            hits = [f for f in candidates if _same(issue, f)]
        if hits:
            right.update((f.finding_id, f) for f in hits)
        else:
            missed.append(issue)
    return Match(list(right.values()), missed)


def _privacy_hits(issue: StoreIssue, findings: list[RunFinding]) -> list[RunFinding]:
    """Apple names the executable that holds the code (the app, an extension); storeready
    names the bundle where it found the API, often a framework that executable embeds. So
    match on the category, preferring findings in the same bundle when there are any."""
    where, category = issue.key.split(":", 1)
    same_category = [f for f in findings if f.subject.rsplit(":", 1)[-1] == category]
    exact = [f for f in same_category if f.subject.rsplit(":", 1)[0] == where]
    return exact or same_category


def _same(issue: StoreIssue, f: RunFinding) -> bool:
    if issue.check == "privacy-reasons":
        inside_app = issue.key.split(".app/", 1)[-1]
        return f.subject.startswith(inside_app + ":")
    return f.subject == issue.key
