"""Release builds must not be debuggable (app stores refuse them), and the network and file
sharing settings in the manifest and its XML configs should not weaken the platform's
defaults: cleartext traffic everywhere, trust in user-added certificates, and FileProvider
paths that share the device root or a whole storage area."""

from __future__ import annotations

from readytoship.android.model import AndroidApp
from readytoship.core import CheckDoc, CheckInfo, Context, Evidence, Finding, Level, Platform

DOC = CheckDoc(
    reads=("Manifest", "Resources"),
    what="Reads `android:debuggable`, `android:usesCleartextTraffic` and "
    "`android:networkSecurityConfig` in the manifest, the compiled network security config, "
    "and FileProvider path files.",
    why="App stores don't accept apps marked debuggable. Since API 28 cleartext (http) traffic "
    "is off by default and, since API 24, apps trust only the system's certificate "
    "authorities; turning either back on for the whole app weakens every connection. Android's "
    "security guidance also warns against FileProvider paths that share the device root or a "
    "whole storage area.",
    fix="Build the release with `debuggable false`. Allow cleartext only for the domains that "
    "need it, in a `<domain-config>`. Trust user-added certificates only inside "
    "`<debug-overrides>`. Share named subdirectories from a FileProvider instead of `.` or "
    "`<root-path>`.",
    example="""[BLOCKER] release-build: Release build is not debuggable and keeps safe defaults
  - (blocker) The manifest sets android:debuggable="true".
      App stores don't accept apps marked debuggable.""",
    limitations=(
        "Network security configs and FileProvider paths are found by their root element "
        "under res/, not through the resource table, so a config the manifest doesn't use is "
        "still reported.",
        "Domain names in a `<domain-config>` are not read.",
        "Cleartext and certificate settings made in code (for example a custom TrustManager or "
        "an HTTP client that ignores the network security config) are not seen.",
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
                title="Not debuggable; no app-wide cleartext, user-certificate trust or broad "
                "FileProvider paths.",
                source=rule.source,
            )
        ]
