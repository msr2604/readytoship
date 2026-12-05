"""release-build (Android) and uiwebview (iOS): store-enforced and default-weakening security
settings read from the built app."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import replace
from pathlib import Path

from helpers import aab, apk, fixture, manifest
from ios_helpers import app_files, info, macho, write_app
from readytoship.android.checks import ReleaseBuild
from readytoship.android.load import load
from readytoship.core import Context, Finding, Level
from readytoship.ios.checks import UIWebViewUse
from readytoship.ios.load import load as load_ios
from readytoship.ios.model import IosApp

Ctx = Callable[..., Context]

NSC = fixture("release-network_security_config.axml")
BROAD = fixture("release-file_paths.axml")
SAFE = fixture("release-safe_paths.axml")


def _levels(findings: Sequence[Finding]) -> list[Level]:
    return [f.level for f in findings]


def _subjects(findings: Sequence[Finding]) -> set[str]:
    return {f.subject for f in findings}


def test_debuggable_cleartext_user_certs_and_broad_paths(tmp_path: Path, ctx: Ctx) -> None:
    files = {"res/xml/network_security_config.xml": NSC, "res/xml/file_paths.xml": BROAD}
    app = load([apk(tmp_path / "r.apk", manifest("release"), files=files)])
    assert app.manifest.debuggable is True
    assert app.manifest.uses_cleartext_traffic is True
    assert app.manifest.has_network_security_config
    assert [p.is_file_provider for p in app.manifest.providers] == [True]

    findings = ReleaseBuild().run(app, ctx())
    by_subject = {f.subject: f for f in findings}
    assert by_subject["app"].level is Level.BLOCKER
    # usesCleartextTraffic is ignored when a network security config is set, so only the
    # config's base-config is reported, not the attribute.
    assert "cleartext" not in by_subject
    assert by_subject["cleartext:res/xml/network_security_config.xml"].level is Level.NOTE
    certs = by_subject["user-certificates:res/xml/network_security_config.xml"]
    assert certs.level is Level.NOTE and "base-config" in certs.title
    paths = by_subject["file-provider:res/xml/file_paths.xml"]
    assert paths.level is Level.NOTE
    assert '<external-path path=".">' in paths.title and "<root-path" in paths.title
    assert "images/" not in paths.title


def test_debug_overrides_and_domain_cleartext_are_not_reported(tmp_path: Path, ctx: Ctx) -> None:
    app = load([apk(tmp_path / "r.apk", manifest("release"), files={"res/xml/n.xml": NSC})])
    (config,) = app.network_configs
    assert config.cleartext == ("base-config", "domain-config")
    assert config.user_certs == ("base-config",)  # the <debug-overrides> one is skipped


def test_narrow_paths_and_a_safe_manifest_are_ok(tmp_path: Path, ctx: Ctx) -> None:
    app = load([apk(tmp_path / "s.apk", manifest("services"), files={"res/xml/p.xml": SAFE})])
    assert app.shared_paths[0].broad == ()
    assert _levels(ReleaseBuild().run(app, ctx())) == [Level.OK]


def test_broad_paths_without_a_file_provider_are_ignored(tmp_path: Path, ctx: Ctx) -> None:
    app = load([apk(tmp_path / "s.apk", manifest("services"), files={"res/xml/p.xml": BROAD})])
    assert _levels(ReleaseBuild().run(app, ctx())) == [Level.OK]


def test_app_wide_cleartext_without_a_config(tmp_path: Path, ctx: Ctx) -> None:
    # Same manifest, minus debuggable and the network security config.
    app = load([apk(tmp_path / "r.apk", manifest("release"))])
    app = replace(
        app, manifest=replace(app.manifest, debuggable=None, has_network_security_config=False)
    )
    findings = ReleaseBuild().run(app, ctx())
    assert _subjects(findings) == {"cleartext"} and _levels(findings) == [Level.NOTE]


def test_bundle_reads_proto_configs(tmp_path: Path, ctx: Ctx) -> None:
    path = aab(
        tmp_path / "r.aab",
        fixture("release-manifest.pb"),
        files={
            "base/res/xml/network_security_config.xml": fixture(
                "release-network_security_config.pb"
            )
        },
    )
    app = load([path])
    assert app.manifest.debuggable is True
    (config,) = app.network_configs
    assert config.path == "res/xml/network_security_config.xml"
    assert config.user_certs == ("base-config",)


def test_unparseable_xml_is_skipped(tmp_path: Path, ctx: Ctx) -> None:
    junk = b"\x03\x00\x08\x00network-security-config"
    app = load([apk(tmp_path / "j.apk", manifest("services"), files={"res/xml/j.xml": junk})])
    assert app.network_configs == ()


# --- iOS: uiwebview ---------------------------------------------------------------------


def _ios(tmp_path: Path, files: dict[str, bytes]) -> IosApp:
    return load_ios([write_app(tmp_path / "Example.app", app_files(info(), files))])


def test_uiwebview_in_a_framework_is_named(tmp_path: Path, ctx: Ctx) -> None:
    files = {
        "Example": macho(["_OBJC_CLASS_$_WKWebView"]),
        "Frameworks/OldAds.framework/OldAds": macho(["_OBJC_CLASS_$_UIWebView"]),
    }
    findings = UIWebViewUse().run(_ios(tmp_path, files), ctx())
    assert _levels(findings) == [Level.DUE]  # refused for new apps only (review 5)
    assert "OldAds" in findings[0].subject
    assert "update the SDK" in (findings[0].fix or "")


def test_no_uiwebview_is_ok(tmp_path: Path, ctx: Ctx) -> None:
    files = {"Example": macho(["_OBJC_CLASS_$_WKWebView"], extra=b"\0UIWebView\0")}
    assert _levels(UIWebViewUse().run(_ios(tmp_path, files), ctx())) == [Level.OK]
