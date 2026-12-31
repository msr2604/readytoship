"""release-build (Android) and uiwebview (iOS): store-enforced and default-weakening security
settings read from the built app."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import replace
from pathlib import Path

from helpers import (
    aab,
    apk,
    certificate,
    fixture,
    manifest,
    pkcs7,
    signing_block,
    with_signing_block,
)
from ios_helpers import app_files, info, macho, write_app
from readytoship.android.checks import ReleaseBuild
from readytoship.android.formats import signing
from readytoship.android.load import SIGNATURE_MAX, load
from readytoship.android.model import Signer
from readytoship.core import UNCHECKED, Context, Finding, Level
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


# --- Debug signing ---------------------------------------------------------------------------

RELEASE_SUBJECT = (("C", "GB"), ("O", "Acme"), ("CN", "Acme Upload"))


def test_a_debug_signed_bundle_is_a_blocker(tmp_path: Path, ctx: Ctx) -> None:
    files = {"META-INF/ANDROIDD.RSA": pkcs7(certificate())}
    app = load([aab(tmp_path / "a.aab", fixture("release-manifest.pb"), files=files)])
    (signer,) = app.signers
    assert signer.is_debug and signer.where == "META-INF/ANDROIDD.RSA"
    by_subject = {f.subject: f for f in ReleaseBuild().run(app, ctx())}
    debug = by_subject["debug-signed"]
    assert debug.level is Level.BLOCKER
    assert debug.source == "https://developer.android.com/studio/publish/app-signing"
    assert "CN=Android Debug" in debug.evidence[0].detail


def test_a_debug_signed_apk_is_found_in_the_signing_block(tmp_path: Path, ctx: Ctx) -> None:
    """apksigner may sign with v2 or v3 only, leaving no META-INF/*.RSA."""
    path = with_signing_block(
        apk(tmp_path / "a.apk", manifest("services")), signing_block(certificate())
    )
    app = load([path])
    assert [s.where for s in app.signers] == ["APK Signature Scheme v2"]
    assert _subjects(ReleaseBuild().run(app, ctx())) == {"debug-signed"}


def test_release_signed_and_unsigned_builds_are_ok(tmp_path: Path, ctx: Ctx) -> None:
    release = pkcs7(certificate(RELEASE_SUBJECT))
    signed = apk(tmp_path / "s.apk", manifest("services"), files={"META-INF/CERT.RSA": release})
    signed = with_signing_block(signed, signing_block(certificate(RELEASE_SUBJECT), 0xF05368C0))
    app = load([signed])
    assert [s.where for s in app.signers] == ["META-INF/CERT.RSA", "APK Signature Scheme v3"]
    assert not any(s.is_debug for s in app.signers)
    assert _levels(ReleaseBuild().run(app, ctx())) == [Level.OK]
    # An unsigned bundle is uploaded for Play App Signing to sign: not a debug signature.
    unsigned = load([aab(tmp_path / "u.aab", fixture("release-manifest.pb"))])
    assert unsigned.signers == ()
    assert "debug-signed" not in _subjects(ReleaseBuild().run(unsigned, ctx()))


def test_only_the_top_level_signature_counts(tmp_path: Path, ctx: Ctx) -> None:
    """A bundle's base/root/META-INF holds library files, not the bundle's signature."""
    files = {"base/root/META-INF/ANDROIDD.RSA": pkcs7(certificate())}
    app = load([aab(tmp_path / "a.aab", fixture("release-manifest.pb"), files=files)])
    assert app.signers == ()


def test_a_signature_that_cant_be_read_is_not_checked(tmp_path: Path, ctx: Ctx) -> None:
    good = pkcs7(certificate())
    files = {"META-INF/CERT.RSA": good[:40], "META-INF/OTHER.EC": b"\x30\x84junk"}
    app = load([apk(tmp_path / "a.apk", manifest("services"), files=files)])
    assert app.signers == ()
    assert app.unread_signatures == ("META-INF/CERT.RSA", "META-INF/OTHER.EC")
    broken = bytearray(signing_block(certificate()))
    broken[8:16] = (10**6).to_bytes(8, "little")  # the first pair claims to be huge
    path = with_signing_block(apk(tmp_path / "b.apk", manifest("services")), bytes(broken))
    app = load([path])
    assert app.signers == () and app.unread_signatures == ("APK Signing Block",)
    [f] = ReleaseBuild().run(app, ctx())
    assert f.level is Level.NOTE and f.tags == (UNCHECKED,)


def test_an_unread_signature_doesnt_hide_a_debug_one(tmp_path: Path, ctx: Ctx) -> None:
    files = {
        "META-INF/BIG.RSA": b"\0" * (SIGNATURE_MAX + 1),
        "META-INF/ANDROIDD.RSA": pkcs7(certificate()),
    }
    app = load([apk(tmp_path / "a.apk", manifest("services"), files=files)])
    assert _subjects(ReleaseBuild().run(app, ctx())) == {"debug-signed", "signature:unread"}


def test_the_debug_subject_needs_both_names() -> None:
    near = certificate((("C", "US"), ("O", "EmberForge"), ("CN", "Android App Debug")))
    assert signing.subject(near) == (("C", "US"), ("O", "EmberForge"), ("CN", "Android App Debug"))
    assert not Signer("x", signing.subject(near)).is_debug
    assert Signer("x", (("CN", "Android Debug"), ("O", "Android"), ("C", "US"))).is_debug
