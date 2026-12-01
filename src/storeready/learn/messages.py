"""Reads App Store Connect emails (ITMS codes) and turns them into outcomes for the findings of
the app's last run: what storeready predicted and the store confirmed is *right*; what the
store flagged and storeready did not is a *miss*.

Only codes storeready has a check for are read. Unknown codes are listed, not guessed at.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from storeready.learn.ledger import RunFinding

_CODE = re.compile(r"ITMS-(\d{5})")
_CATEGORY = re.compile(r"NSPrivacyAccessedAPICategory(\w+)")
_USAGE_KEY = re.compile(r"\b(NS\w+UsageDescription)\b")
_QUOTED_PATH = re.compile(r"[“\"]([^”\"]+?)[”\"]")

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
    key: str  # what to match in a finding's subject: a category, a usage key, a path...
    text: str  # the paragraph it came from


def parse(text: str) -> tuple[list[StoreIssue], list[str]]:
    """Issues storeready can match, and the codes it can't."""
    issues: list[StoreIssue] = []
    unknown: list[str] = []
    for paragraph in _paragraphs(text):
        for code in dict.fromkeys(_CODE.findall(paragraph)):
            check = CHECKS.get(code)
            if check is None:
                unknown.append(code)
                continue
            keys = _keys(code, paragraph)
            issues.extend(StoreIssue(code, check, key, paragraph) for key in keys)
    return issues, sorted(set(unknown))


def _paragraphs(text: str) -> list[str]:
    parts = re.split(r"(?=ITMS-\d{5})", text)
    return [p for p in parts if _CODE.match(p)]


def _keys(code: str, paragraph: str) -> list[str]:
    if code == "91053":
        path = _bundle_of(paragraph)
        return [f"{path}:{c}" for c in dict.fromkeys(_CATEGORY.findall(paragraph))]
    if code == "90683":
        return list(dict.fromkeys(_USAGE_KEY.findall(paragraph)))
    if code == "91061":
        quoted = _QUOTED_PATH.findall(paragraph)
        return [
            f"sdk:{q.rsplit('/', 1)[-1]}" for q in quoted if "/" in q and ".framework/" in q
        ] or ["sdk:?"]
    if code == "91056":
        return [q for q in _QUOTED_PATH.findall(paragraph) if q.endswith(".xcprivacy")] or ["?"]
    return []


def _bundle_of(paragraph: str) -> str:
    """'the app' or 'Frameworks/X.framework' from the quoted binary path, if any."""
    for quoted in _QUOTED_PATH.findall(paragraph):
        if ".framework/" in quoted or ".appex/" in quoted:
            return str(quoted).rsplit("/", 1)[0]
        if "/" not in quoted and quoted:
            return "the app"
    return "*"


@dataclass(frozen=True)
class Match:
    right: list[RunFinding]  # predicted and confirmed
    missed: list[StoreIssue]  # flagged by the store, not predicted


def match(issues: list[StoreIssue], findings: list[RunFinding]) -> Match:
    right: dict[str, RunFinding] = {}
    missed = []
    for issue in issues:
        hits = [f for f in findings if f.check == issue.check and _same(issue, f)]
        if hits:
            right.update((f.finding_id, f) for f in hits)
        else:
            missed.append(issue)
    return Match(list(right.values()), missed)


def _same(issue: StoreIssue, f: RunFinding) -> bool:
    if issue.check == "privacy-manifest":
        where, category = issue.key.split(":", 1)
        bundle, short = f.subject.rsplit(":", 1)
        return short == category and (where == "*" or bundle == where)
    if issue.check == "sdk-manifests":
        return issue.key == "sdk:?" or f.subject == issue.key
    if issue.check == "privacy-reasons":
        return issue.key == "?" or f.subject.startswith(issue.key.split("/", 1)[-1])
    return f.subject == issue.key
