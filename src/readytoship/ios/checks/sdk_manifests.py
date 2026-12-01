"""SDKs on Apple's list must ship their own privacy manifest.

Listed SDKs show up as embedded frameworks (dynamic) or as resource bundles named after them
(static). A static SDK with no resource bundle can't be seen from the built app.
"""

from __future__ import annotations

from readytoship.core import CheckDoc, CheckInfo, Context, Evidence, Finding, Level, Platform
from readytoship.ios.model import IosApp

DOC = CheckDoc(
    reads=("Frameworks and SDK bundles", "Privacy manifests"),
    what="Recognises the SDKs on Apple's list of commonly used third-party SDKs, as embedded "
    "frameworks or as resource bundles named after them, and checks that each ships a privacy "
    "manifest.",
    why="New apps, and updates that add a listed SDK, must include that SDK's privacy manifest "
    "(and a signature for binary SDKs). Otherwise App Store Connect refuses them (ITMS-91061).",
    fix="Update the SDK to a version that includes `PrivacyInfo.xcprivacy`.",
    example="""[BLOCKER] sdk-manifests: Listed third-party SDKs ship privacy manifests
  - (blocker) Kingfisher is on Apple's list but ships without a privacy manifest (Kingfisher_Kingfisher.bundle).""",
    limitations=(
        "A static SDK is recognised only if it ships a resource bundle named after it. An SDK "
        "merged into another framework is not recognised.",
        "SDK signatures are not checked.",
    ),
)


class SdkManifests:
    info = CheckInfo(
        id="sdk-manifests",
        platform=Platform.IOS,
        title="Listed third-party SDKs ship privacy manifests",
        rules=("ios.privacy",),
        doc=DOC,
    )

    def run(self, app: IosApp, ctx: Context) -> list[Finding]:
        rule = ctx.rule("ios.privacy")
        source: str = rule["sdk_source"]
        listed = set(rule["sdks"])
        found: dict[str, tuple[str, bool]] = {}  # sdk -> (where, has manifest)
        for bundle in app.bundles:
            if bundle.kind == "framework" and bundle.name in listed:
                found[bundle.name] = (bundle.path, bool(bundle.manifests))
        for resources in app.resource_bundles:
            sdk = resources.sdk_name(listed)
            if sdk is not None:
                where, had = found.get(sdk, (resources.path, False))
                found[sdk] = (where, had or resources.has_manifest)
        if not found:
            return [
                Finding(
                    self.info.id, Level.OK, "app", "No SDK from Apple's list found.", source=source
                )
            ]
        missing = sorted((sdk, where) for sdk, (where, has) in found.items() if not has)
        if not missing:
            names = ", ".join(sorted(found))
            return [
                Finding(
                    self.info.id,
                    Level.OK,
                    "app",
                    f"{len(found)} SDK{'s' if len(found) != 1 else ''} from Apple's "
                    f"list, each with a privacy manifest: {names}.",
                    source=source,
                )
            ]
        return [
            Finding(
                self.info.id,
                Level.BLOCKER,
                subject=f"sdk:{sdk}",
                title=f"{sdk} is on Apple's list but ships without a privacy manifest ({where}).",
                detail="New apps, and updates that add a listed SDK, need its privacy manifest "
                "(and a signature for binary SDKs).",
                evidence=(Evidence("bundle", f"{where} has no PrivacyInfo.xcprivacy", where),),
                fix=f"Update {sdk} to a version that includes PrivacyInfo.xcprivacy.",
                owner=f"sdk:{sdk}",
                source=source,
            )
            for sdk, where in missing
        ]
