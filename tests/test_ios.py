from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest

from ios_helpers import app_files, fat, info, macho, manifest, write_app, write_ipa
from storeready import rules
from storeready.cli import main
from storeready.finding import Level
from storeready.ios import app as app_mod
from storeready.ios import checks
from storeready.ios import macho as macho_mod

IOS = rules.load()["ios"]
TODAY = date(2026, 11, 30)
FILE_TIME = "NSPrivacyAccessedAPICategoryFileTimestamp"
DEFAULTS = "NSPrivacyAccessedAPICategoryUserDefaults"


def _app(tmp_path: Path, files: dict[str, bytes], **info_overrides: object) -> app_mod.App:
    root = write_app(tmp_path / "Example.app", app_files(info(**info_overrides), files))
    return app_mod.open_app(root)


# --- Mach-O ---------------------------------------------------------------------------


def test_reads_only_imported_symbols() -> None:
    data = macho(["_stat", "_OBJC_CLASS_$_NSUserDefaults"], defines=("_main",))
    assert macho_mod.imported_symbols(data) == {"_stat", "_OBJC_CLASS_$_NSUserDefaults"}


def test_reads_every_slice_of_a_universal_binary() -> None:
    data = fat(macho(["_stat"]), macho(["_mach_absolute_time"]))
    assert macho_mod.is_macho(data)
    assert macho_mod.imported_symbols(data) == {"_stat", "_mach_absolute_time"}


def test_rejects_non_macho() -> None:
    assert not macho_mod.is_macho(b"#!/bin/sh\n")
    with pytest.raises(macho_mod.MachOError):
        macho_mod.imported_symbols(b"\0" * 64)


# --- Opening .app and .ipa ----------------------------------------------------------------


def test_opens_app_folder_and_ipa_the_same(tmp_path: Path) -> None:
    files = app_files(
        info(),
        {
            "Example": macho(["_stat"]),
            "Frameworks/Flutter.framework/Flutter": macho(["_mach_absolute_time"]),
            "Frameworks/Flutter.framework/PrivacyInfo.xcprivacy": manifest(),
            "PlugIns/Share.appex/Share": macho([]),
            "Lottie_Privacy.bundle/PrivacyInfo.xcprivacy": manifest(),
        },
    )
    folder = app_mod.open_app(write_app(tmp_path / "Example.app", files))
    ipa = app_mod.open_app(write_ipa(tmp_path / "Example.ipa", files))
    for app in (folder, ipa):
        assert app.bundle_id == "com.example.app"
        kinds = {b.path: b.kind for b in app.bundles}
        assert kinds == {
            "": "app",
            "Frameworks/Flutter.framework": "framework",
            "PlugIns/Share.appex": "extension",
        }
        main_bundle = app.bundles[0]
        assert [b.path for b in main_bundle.binaries] == ["Example"]
        assert main_bundle.has_manifest  # from the static SDK's resource bundle
        assert [r.sdk_name({"Lottie"}) for r in app.resource_bundles] == ["Lottie"]


def test_ipa_needs_one_app(tmp_path: Path) -> None:
    empty = write_ipa(tmp_path / "x.ipa", {}, app_name="")
    with pytest.raises(app_mod.AppError):
        app_mod.open_app(empty)


# --- Xcode / SDK ----------------------------------------------------------------------------


def test_current_build_is_ok(tmp_path: Path) -> None:
    finding = checks.sdk(_app(tmp_path, {}), IOS["sdk"], TODAY)
    assert finding.level is Level.OK and "Xcode 26" in finding.title


@pytest.mark.parametrize(
    ("overrides", "text"),
    [
        ({"DTXcode": "1640", "DTSDKName": "iphoneos18.4"}, "Xcode 16"),
        ({"MinimumOSVersion": "12.0"}, "MinimumOSVersion 12.0"),
        ({"DTXcode": None}, "doesn't record"),
    ],
)
def test_old_toolchain_or_target_is_refused(
    tmp_path: Path, overrides: dict[str, object], text: str
) -> None:
    finding = checks.sdk(_app(tmp_path, {}, **overrides), IOS["sdk"], TODAY)
    assert finding.level is Level.BLOCKER and any(text in w for w in finding.where)


def test_simulator_build_is_flagged(tmp_path: Path) -> None:
    app = _app(tmp_path, {}, DTSDKName="iphonesimulator26.0")
    assert checks.sdk(app, IOS["sdk"], TODAY).level is Level.NOTE


# --- Liquid Glass and iPad ------------------------------------------------------------------


def test_liquid_glass_key(tmp_path: Path) -> None:
    rule = IOS["liquid_glass"]
    assert checks.liquid_glass(_app(tmp_path / "a", {}), rule).level is Level.OK
    kept = checks.liquid_glass(_app(tmp_path / "b", {}, UIDesignRequiresCompatibility=True), rule)
    assert kept.level is Level.BREAKS and "until you build for iOS 27" in kept.title
    ignored = checks.liquid_glass(
        _app(tmp_path / "c", {}, UIDesignRequiresCompatibility=True, DTSDKName="iphoneos27.0"),
        rule,
    )
    assert "ignored" in ignored.title


def test_full_screen_only_matters_on_ipad(tmp_path: Path) -> None:
    rule = IOS["full_screen"]
    ipad = _app(tmp_path / "a", {}, UIRequiresFullScreen=True)
    phone = _app(tmp_path / "b", {}, UIRequiresFullScreen=True, UIDeviceFamily=[1])
    assert checks.full_screen(ipad, rule).level is Level.NOTE
    assert checks.full_screen(phone, rule).level is Level.OK


# --- Required-reason APIs -------------------------------------------------------------------


def test_undeclared_use_is_refused(tmp_path: Path) -> None:
    app = _app(
        tmp_path, {"Example": macho(["_NSFileCreationDate", "_OBJC_CLASS_$_NSUserDefaults"])}
    )
    finding = checks.required_reason_apis(app, IOS["privacy"])
    assert finding.level is Level.BLOCKER and len(finding.where) == 2
    assert all("no manifest in the app declares" in w for w in finding.where)


def test_declared_use_passes(tmp_path: Path) -> None:
    app = _app(
        tmp_path,
        {
            "Example": macho(["_NSFileCreationDate", "_OBJC_CLASS_$_NSUserDefaults"]),
            "PrivacyInfo.xcprivacy": manifest(FILE_TIME, DEFAULTS),
        },
    )
    assert checks.required_reason_apis(app, IOS["privacy"]).level is Level.OK


def test_selector_names_alone_are_only_a_note(tmp_path: Path) -> None:
    app = _app(
        tmp_path,
        {"Example": macho([], extra=b"\0systemUptime\0"), "PrivacyInfo.xcprivacy": manifest()},
    )
    finding = checks.required_reason_apis(app, IOS["privacy"])
    assert finding.level is Level.NOTE
    assert "may use system boot time" in finding.where[0]


def test_framework_covered_by_the_app_manifest_is_a_note(tmp_path: Path) -> None:
    app = _app(
        tmp_path,
        {
            "Example": macho([]),
            "PrivacyInfo.xcprivacy": manifest(DEFAULTS),
            "Frameworks/Net.framework/Net": macho(["_OBJC_CLASS_$_NSUserDefaults"]),
        },
    )
    finding = checks.required_reason_apis(app, IOS["privacy"])
    assert finding.level is Level.NOTE
    assert finding.where[0].startswith("Frameworks/Net.framework:")
    assert "declared only by another bundle" in finding.where[0]


def test_framework_use_declared_nowhere_blocks(tmp_path: Path) -> None:
    app = _app(
        tmp_path,
        {
            "Example": macho([]),
            "PrivacyInfo.xcprivacy": manifest(FILE_TIME),
            "Frameworks/Net.framework/Net": macho(["_OBJC_CLASS_$_NSUserDefaults"]),
        },
    )
    finding = checks.required_reason_apis(app, IOS["privacy"])
    assert finding.level is Level.BLOCKER
    assert finding.where[0].startswith("Frameworks/Net.framework:")


def test_ipa_without_payload_folder(tmp_path: Path) -> None:
    import zipfile

    path = tmp_path / "flat.ipa"
    with zipfile.ZipFile(path, "w") as zf:
        for name, data in app_files(info(), {"Example": macho([])}).items():
            zf.writestr(f"Example.app/{name}", data)
    assert app_mod.open_app(path).bundle_id == "com.example.app"


def test_getattrlist_is_covered_by_either_category(tmp_path: Path) -> None:
    app = _app(
        tmp_path, {"Example": macho(["_getattrlist"]), "PrivacyInfo.xcprivacy": manifest(FILE_TIME)}
    )
    assert checks.required_reason_apis(app, IOS["privacy"]).level is Level.OK


# --- Listed SDKs ----------------------------------------------------------------------------


def test_listed_sdks_need_manifests(tmp_path: Path) -> None:
    app = _app(
        tmp_path,
        {
            "Frameworks/Flutter.framework/Flutter": macho([]),
            "Frameworks/hermes.framework/hermes": macho([]),
            "Frameworks/hermes.framework/PrivacyInfo.xcprivacy": manifest(),
            "Frameworks/MyOwn.framework/MyOwn": macho([]),
            "Kingfisher_Kingfisher.bundle/image.png": b"png",
        },
    )
    finding = checks.sdk_manifests(app, IOS["privacy"])
    assert finding.level is Level.BLOCKER
    assert set(finding.where) == {"Frameworks/Flutter.framework", "Kingfisher_Kingfisher.bundle"}


def test_flutter_plugin_bundle_names_with_underscores(tmp_path: Path) -> None:
    app = _app(
        tmp_path,
        {
            "url_launcher_ios_url_launcher_ios.bundle/PrivacyInfo.xcprivacy": manifest(),
            "path_provider_foundation_path_provider_foundation.bundle/Info.plist": b"x",
            "shared_preferences_foundation_x.bundle/Info.plist": b"x",
        },
    )
    finding = checks.sdk_manifests(app, IOS["privacy"])
    # url_launcher_ios (not url_launcher) and path_provider are on Apple's list;
    # shared_preferences_foundation is not (only shared_preferences_ios is).
    assert finding.level is Level.BLOCKER
    assert finding.where == ("path_provider_foundation_path_provider_foundation.bundle",)
    assert "of 2 SDKs" in finding.title


def test_no_listed_sdk_is_ok(tmp_path: Path) -> None:
    app = _app(tmp_path, {"Frameworks/MyOwn.framework/MyOwn": macho([])})
    assert checks.sdk_manifests(app, IOS["privacy"]).level is Level.OK


# --- Command line ---------------------------------------------------------------------------


def test_cli_checks_an_ipa(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    good = write_ipa(tmp_path / "good.ipa", app_files(info(), {"Example": macho([])}))
    bad = write_ipa(
        tmp_path / "bad.ipa", app_files(info(), {"Example": macho(["_mach_absolute_time"])})
    )
    assert main(["check", str(good)]) == 0
    assert "com.example.app" in capsys.readouterr().out
    assert main(["check", str(bad)]) == 1
    assert main(["check", str(good), str(bad)]) == 2  # one iOS app at a time
    assert main(["check", str(tmp_path / "notes.txt")]) == 2
