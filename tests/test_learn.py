from __future__ import annotations

from pathlib import Path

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


def test_export_holds_only_counts() -> None:
    body = share.export({"privacy-manifest/selector": Counts(3, 1)}, {"x/missed:91053": 2})
    assert set(body) == {"format", "tool_version", "signals", "misses", "id"}
    assert body["signals"] == {"privacy-manifest/selector": {"right": 3, "wrong": 1}}


def test_merge_caps_each_export_and_drops_duplicates() -> None:
    honest = share.export({"s/symbol": Counts(10, 0)}, {})
    flood = share.export({"s/symbol": Counts(0, 1000)}, {})
    merged = share.merge([honest, honest, flood])  # the duplicate counts once
    c = merged["s/symbol"]
    assert (c.right, c.wrong, c.contributors) == (10, share.CAP_PER_EXPORT, 2)
    toml = share.to_toml(merged)
    assert calibration.load_prior(toml) == {}  # 2 contributors: not enough yet


# --- Store messages -------------------------------------------------------------------

EMAIL = """
Dear Developer,
We identified one or more issues with a recent delivery for the following app:
ITMS-91053: Missing API declaration - Your app's code in the "Frameworks/Net.framework/Net"
file references one or more APIs that require reasons, including the following API
categories: NSPrivacyAccessedAPICategoryUserDefaults.

ITMS-91053: Missing API declaration - Your app's code in the "Example" file references one or
more APIs that require reasons, including: NSPrivacyAccessedAPICategoryDiskSpace.

ITMS-90683: Missing purpose string in Info.plist - Your app's code references one or more APIs
that access sensitive user data. The Info.plist file should contain a NSCameraUsageDescription.

ITMS-90999: Something storeready doesn't know.
"""


def test_reads_store_email_and_matches_findings() -> None:
    issues, unknown = messages.parse(EMAIL)
    assert unknown == ["90999"]
    assert {i.key for i in issues} == {
        "Frameworks/Net.framework:UserDefaults",
        "the app:DiskSpace",
        "NSCameraUsageDescription",
    }
    findings = [
        RunFinding(
            "p1",
            "privacy-manifest",
            "Frameworks/Net.framework:UserDefaults",
            "note",
            "privacy-manifest/symbol",
        ),
        RunFinding(
            "u1",
            "usage-descriptions",
            "NSCameraUsageDescription",
            "blocker",
            "usage-descriptions/symbol",
        ),
        RunFinding(
            "p2", "privacy-manifest", "the app:FileTimestamp", "blocker", "privacy-manifest/symbol"
        ),
    ]
    result = messages.match(issues, findings)
    assert {f.finding_id for f in result.right} == {"p1", "u1"}
    assert [i.key for i in result.missed] == ["the app:DiskSpace"]


def test_ledger_round_trip(tmp_path: Path) -> None:
    from storeready.learn.ledger import Ledger

    ledger = Ledger(tmp_path / "l.sqlite3")
    ledger.outcome("com.x", "f1", "c/symbol", "right", "user")
    ledger.outcome("com.x", "f2", "c/symbol", "wrong", "user")
    ledger.outcome("com.x", None, "c/missed:91053", "missed", "store-email")
    assert ledger.counts() == {"c/symbol": Counts(1, 1)}
    assert ledger.misses() == {"c/missed:91053": 1}
    assert ledger.rejected("com.x") == {"f2"}
