from __future__ import annotations

from pathlib import Path

import pytest

from storeready.core import Evidence, Finding, Level
from storeready.learn import calibration, messages, share
from storeready.learn.calibration import Calibration, Counts
from storeready.learn.ledger import RunFinding

SELECTOR = (Evidence("selector", "activeInputModes"),)


def _note(**kw: object) -> Finding:
    base = dict(
        check="privacy-manifest",
        level=Level.NOTE,
        subject="the app:ActiveKeyboards",
        title="t",
        evidence=SELECTOR,
        strong_level=Level.BLOCKER,
    )
    base.update(kw)
    return Finding(**base)  # type: ignore[arg-type]


# --- Calibration ----------------------------------------------------------------------


def test_no_history_changes_nothing() -> None:
    f = _note()
    assert Calibration({}, {}).adjust(f) is f


def test_reliable_evidence_promotes_a_note() -> None:
    cal = Calibration({}, {"privacy-manifest/selector": Counts(right=12, wrong=0)})
    f = cal.adjust(_note())
    assert f.level is Level.BLOCKER and f.learned is not None
    assert "raised to blocker" in f.learned.note and "12 of 12" in f.learned.note


def test_unreliable_evidence_demotes_a_blocker() -> None:
    cal = Calibration({}, {"privacy-manifest/selector": Counts(right=1, wrong=9)})
    f = cal.adjust(_note(level=Level.BLOCKER, strong_level=None))
    assert f.level is Level.NOTE and f.strong_level is Level.BLOCKER
    assert f.learned is not None and "lowered to note" in f.learned.note


def test_too_little_history_only_annotates() -> None:
    cal = Calibration({}, {"privacy-manifest/selector": Counts(right=3, wrong=0)})
    f = cal.adjust(_note())
    assert f.level is Level.NOTE and f.learned is not None and "3 of 3" in f.learned.note


def test_community_prior_needs_enough_contributors() -> None:
    text = """
[signals."privacy-manifest/selector"]
right = 40
wrong = 0
contributors = 2

[signals."usage-descriptions/symbol"]
right = 30
wrong = 2
contributors = 5
"""
    prior = calibration.load_prior(text)
    assert set(prior) == {"usage-descriptions/symbol"}
    cal = Calibration(prior, {"usage-descriptions/symbol": Counts(1, 0)})
    assert cal.counts("usage-descriptions/symbol").right == 31


# --- Sharing --------------------------------------------------------------------------

INSTALL_A, INSTALL_B = "a" * 32, "b" * 32


def test_export_holds_only_counts_and_an_install_id() -> None:
    body = share.export(
        {"privacy-manifest/selector": Counts(3, 1)}, {"x/missed:91053": 2}, INSTALL_A
    )
    assert set(body) == {"format", "tool_version", "install", "exported_at", "signals", "misses"}
    assert body["signals"] == {"privacy-manifest/selector": {"right": 3, "wrong": 1}}


def test_merge_counts_each_install_once_and_caps_it() -> None:
    old = share.export({"s/symbol": Counts(2, 0)}, {}, INSTALL_A)
    new = share.export({"s/symbol": Counts(10, 0)}, {}, INSTALL_A)  # same install, later
    flood = share.export({"s/symbol": Counts(0, 1000)}, {}, INSTALL_B)
    merged, skipped = share.merge([old, new, flood])
    c = merged["s/symbol"]
    assert (c.right, c.wrong, c.contributors) == (10, share.CAP_PER_INSTALL, 2)
    assert skipped == []
    assert calibration.load_prior(share.to_toml(merged)) == {}  # 2 installs: not enough yet


@pytest.mark.parametrize(
    "bad",
    [
        {"s/symbol": {"right": -5, "wrong": 0}},
        {"s/symbol": {"right": 1.5, "wrong": 0}},
        {'x"]\ncontributors = 99\n[signals."y/z': {"right": 1, "wrong": 0}},
    ],
)
def test_merge_rejects_malformed_exports(bad: dict[str, object]) -> None:
    body = share.export({}, {}, INSTALL_A)
    body["signals"] = bad
    merged, skipped = share.merge([body])
    assert merged == {} and len(skipped) == 1


# --- Store messages -------------------------------------------------------------------
# The wording below follows real App Store Connect emails quoted in public GitHub issues,
# including their quirks: curly quotes, "-Your" with no space, an en dash, a no-break space.

EMAIL = """
Dear Developer,
ITMS-91053: Missing API declaration - Your app’s code in the “PlugIns/NSE.appex/NSE” file
references one or more APIs that require reasons, including the following API categories:
NSPrivacyAccessedAPICategoryUserDefaults. While no action is required at this time...

ITMS-91053: Missing API declaration - Your app’s code in the “Example” file references one
or more APIs that require reasons, including: NSPrivacyAccessedAPICategoryDiskSpace.

ITMS-90683: Missing Purpose String in Info.plist - Your app's code references one or more
APIs that access sensitive user data. The Info.plist file for the “Example.app” bundle
should contain a NSCameraUsageDescription key with a user-facing purpose string.

ITMS-91061: Missing privacy manifest -Your app includes "Frameworks/Stipop.framework/Stipop",
which includes OneSignalOutcomes, an SDK that was identified in the documentation as a
commonly used third-party SDK.

ITMS-91065: Missing signature – Your app includes "Frameworks/Stipop.framework/Stipop".
"""


def test_reads_real_email_wording() -> None:
    parsed = messages.parse(EMAIL)
    assert {i.key for i in parsed.issues} == {
        "PlugIns/NSE.appex:UserDefaults",
        "the app:DiskSpace",
        "NSCameraUsageDescription",
        "sdk:OneSignalOutcomes",  # the SDK named, not the framework that contains it
    }
    assert parsed.unknown == ["91065"] and parsed.unreadable == []


def test_bare_codes_and_unreadable_issues_yield_nothing() -> None:
    subject_only = messages.parse("Subject: ITMS-91061: Missing privacy manifest\n")
    assert subject_only.issues == [] and subject_only.unreadable == []
    truncated = messages.parse("ITMS-91061: Missing privacy manifest - Your app includes …")
    assert truncated.issues == [] and truncated.unreadable == ["91061"]


def test_matches_api_categories_across_executable_and_framework() -> None:
    """Apple names the executable; storeready names the framework where it found the API."""
    issues = messages.parse(EMAIL).issues
    findings = [
        RunFinding(
            "p1",
            "privacy-manifest",
            "Frameworks/OneSignalCore.framework:UserDefaults",
            Level.NOTE,
            Level.BLOCKER,
            "privacy-manifest:declared-elsewhere/symbol",
        ),
        RunFinding(
            "p2",
            "privacy-manifest",
            "the app:FileTimestamp",
            Level.BLOCKER,
            None,
            "privacy-manifest:undeclared/symbol",
        ),
        RunFinding(
            "u1",
            "usage-descriptions",
            "NSCameraUsageDescription",
            Level.BLOCKER,
            None,
            "usage-descriptions/symbol",
        ),
        RunFinding(
            "s1", "sdk-manifests", "sdk:Lottie", Level.BLOCKER, None, "sdk-manifests/bundle"
        ),
    ]
    result = messages.match(issues, findings)
    assert {f.finding_id for f in result.right} == {"p1", "u1"}
    assert {i.key for i in result.missed} == {"the app:DiskSpace", "sdk:OneSignalOutcomes"}


def test_ledger_outcomes_are_idempotent_and_latest_verdict_wins(tmp_path: Path) -> None:
    from storeready.learn.ledger import Ledger, Run

    ledger = Ledger(tmp_path / "l.sqlite3")
    run_ = Run(1, "ios", "com.x", "1.0", ())
    f1 = RunFinding("f1", "c", "s1", Level.BLOCKER, None, "c/symbol")
    f2 = RunFinding("f2", "c", "s2", Level.NOTE, Level.BLOCKER, "c/symbol")
    assert ledger.outcome(run_, f1, "right", "store-email")
    assert not ledger.outcome(run_, f1, "right", "store-email")  # repeated: not counted again
    ledger.outcome(run_, f2, "wrong", "user")
    ledger.outcome(run_, f2, "right", "user")  # the user changed their mind
    ledger.outcome(run_, None, "missed", "store-email", signal="c/missed:91053", key="k")
    assert ledger.counts() == {"c/symbol": Counts(2, 0)}
    assert ledger.misses() == {"c/missed:91053": 1}
    assert ledger.rejected("com.x") == frozenset()
    assert f2.claims_refusal and f1.claims_refusal
