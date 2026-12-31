"""Release builds must not be debuggable, test-only or signed with the debug key (app stores
refuse them), and the
network and file sharing settings in the manifest and its XML configs should not weaken the
platform's defaults: cleartext traffic everywhere, trust in user-added certificates, and
FileProvider paths that share the device root or a whole storage area."""

from __future__ import annotations

from readytoship.android.model import AndroidApp
from readytoship.core import (
    UNCHECKED,
    CheckDoc,
    CheckInfo,
    Context,
    Evidence,
    Finding,
    Level,
    Platform,
)

DOC = CheckDoc(
    reads=("Manifest", "Resources", "Signature"),
    what="Reads `android:debuggable`, `android:testOnly`, `android:usesCleartextTraffic` and "
    "`android:networkSecurityConfig` in the manifest, the compiled network security config, "
    "FileProvider path files, and the signing certificates: the JAR signature "
    "(`META-INF/*.RSA`, `*.DSA`, `*.EC`, the only kind an App Bundle has) and, in an APK, the "
    "v2 and v3 signing block.",
    why="App stores don't accept apps marked debuggable, and a build marked `testOnly` (which "
    "Android Studio's Run button makes) installs only through adb and can't be published to "
    "Google Play. Google Play also refuses an APK or App Bundle signed with the Android SDK's "
    "debug certificate (`CN=Android Debug, O=Android, C=US`, from "
    '`~/.android/debug.keystore`): "You uploaded an APK or Android App Bundle that was signed '
    'in debug mode." An unsigned build is not reported. Since API 28 cleartext (http) traffic '
    "is off by default and, since API 24, apps trust only the system's certificate "
    "authorities; turning either back on for the whole app weakens every connection. Android's "
    "security guidance also warns against FileProvider paths that share the device root or a "
    "whole storage area.",
    fix="Build the release with `debuggable false`, with Gradle or Build > Generate Signed "
    "App Bundle or APK rather than the Run button. Sign it with your upload key (a "
    "`signingConfig` for the release build type), not the debug keystore. Allow cleartext only for the domains that "
    "need it, in a `<domain-config>`. Trust user-added certificates only inside "
    "`<debug-overrides>`. Share named subdirectories from a FileProvider instead of `.` or "
    "`<root-path>`.",
    example="""BLOCKER: the store refuses it now

  The manifest sets android:debuggable="true".  [release-build]
    App stores don't accept apps marked debuggable.""",
    limitations=(
        "Network security configs and FileProvider paths are found by their root element "
        "under res/, not through the resource table, so a config the manifest doesn't use is "
        "still reported.",
        "Domain names in a `<domain-config>` are not read.",
        "Signatures are not verified: the check reads the certificates' subject names only, so "
        "a different key whose certificate copies the debug subject is reported too. A build "
        "signed with the wrong (but not the debug) key isn't seen; that needs the upload "
        "certificate registered in Play Console. When a signature can't be read, a note says so.",
        "Cleartext and certificate settings made in code (for example a custom TrustManager or "
        "an HTTP client that ignores the network security config) are not seen.",
        "An attribute set through a resource reference (`@bool/...`) is read from the app's "
        "resource table when it has one value for every configuration; otherwise a note says "
        "the value couldn't be read.",
    ),
    since="0.6.0",
)


class ReleaseBuild:
    info = CheckInfo(
        id="release-build",
        platform=Platform.ANDROID,
        title="Release build is not debuggable and keeps safe defaults",
        rules=("android.release_build",),
        doc=DOC,
    )

    def run(self, app: AndroidApp, ctx: Context) -> list[Finding]:
        rule = ctx.rule("android.release_build")
        m = app.manifest
        findings: list[Finding] = []

        if m.debuggable is True:
            findings.append(
                Finding(
                    self.info.id,
                    Level.BLOCKER,
                    subject="app",
                    title='The manifest sets android:debuggable="true".',
                    detail="App stores don't accept apps marked debuggable, and a debuggable "
                    "app lets anyone with the device attach a debugger and read its data.",
                    evidence=(Evidence("manifest", "debuggable=true", "AndroidManifest.xml"),),
                    fix="Build the release variant (debuggable false), or remove "
                    "android:debuggable from the manifest.",
                    source=rule.source,
                )
            )

        if m.test_only is True:
            findings.append(
                Finding(
                    self.info.id,
                    Level.BLOCKER,
                    subject="test-only",
                    title='The manifest sets android:testOnly="true".',
                    detail="A test-only build installs only through adb (adb install -t) and "
                    "can't be published to Google Play. Android Studio adds the attribute "
                    "when it builds for the Run button.",
                    evidence=(Evidence("manifest", "testOnly=true", "AndroidManifest.xml"),),
                    fix="Build with Gradle (assembleRelease or bundleRelease) or Build > "
                    "Generate Signed App Bundle or APK, not the Run button.",
                    source=rule["test_only_source"],
                )
            )

        debug = [s for s in app.signers if s.is_debug]
        if debug:
            findings.append(
                Finding(
                    self.info.id,
                    Level.BLOCKER,
                    subject="debug-signed",
                    title="Signed with the Android debug certificate (CN=Android Debug).",
                    detail="Google Play refuses an APK or App Bundle signed in debug mode. The "
                    "build tools create the debug key in ~/.android/debug.keystore and use it "
                    "when the release build type has no signing config of its own.",
                    evidence=tuple(Evidence("signature", s.name, s.where) for s in debug),
                    fix="Sign the release with your upload key: add a signingConfig to the "
                    "release build type, or use Build > Generate Signed App Bundle or APK.",
                    source=rule["debug_signing_source"],
                )
            )

        if app.unread_signatures:
            findings.append(
                Finding(
                    self.info.id,
                    Level.NOTE,
                    subject="signature:unread",
                    title="Couldn't read a signature of this build, so readytoship can't rule out "
                    "the debug certificate.",
                    detail="Google Play refuses an APK or App Bundle signed in debug mode.",
                    evidence=tuple(
                        Evidence("signature", "unreadable", where)
                        for where in app.unread_signatures
                    ),
                    fix="Look at the certificate yourself: keytool -printcert -jarfile app.aab, or "
                    "apksigner verify --print-certs app.apk. It must not say CN=Android Debug.",
                    source=rule["debug_signing_source"],
                    tags=(UNCHECKED,),
                )
            )

        for name in ("debuggable", "testOnly", "usesCleartextTraffic"):
            # With a network security config, Android 7+ ignores usesCleartextTraffic.
            ignored = name == "usesCleartextTraffic" and m.has_network_security_config
            if name not in m.by_reference or ignored:
                continue
            findings.append(
                Finding(
                    self.info.id,
                    Level.NOTE,
                    subject=f"{name}:reference",
                    title=f"android:{name} is set through a resource reference, which "
                    "readytoship couldn't resolve.",
                    detail="Check that it resolves to false in the build you release.",
                    evidence=(Evidence("manifest", f"{name}=@...", "AndroidManifest.xml"),),
                    fix=f"Set android:{name} to true or false in the manifest or the build file.",
                    source=rule.source,
                    tags=(UNCHECKED,),
                )
            )

        # With a network security config, Android 7+ ignores usesCleartextTraffic.
        if m.uses_cleartext_traffic is True and not m.has_network_security_config:
            findings.append(
                Finding(
                    self.info.id,
                    Level.NOTE,
                    subject="cleartext",
                    title="The manifest allows cleartext (http) traffic for the whole app "
                    '(android:usesCleartextTraffic="true").',
                    detail="Traffic to every domain may then go unencrypted.",
                    evidence=(
                        Evidence("manifest", "usesCleartextTraffic=true", "AndroidManifest.xml"),
                    ),
                    fix="Remove the attribute and allow cleartext only for the domains that "
                    "need it, in a network security config <domain-config>.",
                    source=rule["cleartext_source"],
                )
            )
        for config in app.network_configs:
            if "base-config" in config.cleartext:
                findings.append(
                    Finding(
                        self.info.id,
                        Level.NOTE,
                        subject=f"cleartext:{config.path}",
                        title="The network security config allows cleartext (http) traffic "
                        "for every domain.",
                        detail='<base-config cleartextTrafficPermitted="true"> applies to all '
                        "connections the config covers.",
                        evidence=(
                            Evidence(
                                "resources",
                                "base-config cleartextTrafficPermitted=true",
                                config.path,
                            ),
                        ),
                        fix="Allow cleartext only in a <domain-config> for the domains that "
                        "need it.",
                        source=rule["cleartext_source"],
                    )
                )
            if config.user_certs:
                where = " and ".join(sorted(set(config.user_certs)))
                findings.append(
                    Finding(
                        self.info.id,
                        Level.NOTE,
                        subject=f"user-certificates:{config.path}",
                        title=f"The network security config trusts user-added certificates "
                        f"in {where}.",
                        detail="Since API 24 apps trust only system certificate authorities by "
                        "default; trusting user-added ones lets a certificate installed on "
                        "the device intercept the app's TLS traffic.",
                        evidence=(Evidence("resources", 'certificates src="user"', config.path),),
                        fix="Trust user-added certificates only inside <debug-overrides>, "
                        "which apply to debuggable builds only.",
                        source=rule["network_config_source"],
                    )
                )
        if any(p.is_file_provider for p in m.providers):
            for paths in app.shared_paths:
                if not paths.broad:
                    continue
                findings.append(
                    Finding(
                        self.info.id,
                        Level.NOTE,
                        subject=f"file-provider:{paths.path}",
                        title="FileProvider paths share a whole directory tree: "
                        + ", ".join(paths.broad)
                        + ".",
                        detail="An app that receives a content URI from this FileProvider can "
                        "be granted any file under these directories.",
                        evidence=tuple(Evidence("resources", b, paths.path) for b in paths.broad),
                        fix='Share named subdirectories (for example path="images/") and '
                        "don't use <root-path>.",
                        source=rule["file_provider_source"],
                    )
                )

        if findings:
            return findings
        return [
            Finding(
                self.info.id,
                Level.OK,
                subject="app",
                title="Not debuggable, test-only or debug-signed; no app-wide cleartext, "
                "user-certificate trust or broad FileProvider paths.",
                source=rule.source,
            )
        ]
