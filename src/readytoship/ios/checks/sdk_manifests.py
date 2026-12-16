"""SDKs on Apple's list must ship their own privacy manifest.

Listed SDKs show up as embedded frameworks (dynamic) or as resource bundles named after them
(static). A static SDK with no resource bundle can't be seen from the built app.
"""

from __future__ import annotations

from collections.abc import Mapping

from readytoship.core import CheckDoc, CheckInfo, Context, Evidence, Finding, Level, Platform
from readytoship.ios.model import IosApp

DOC = CheckDoc(
    reads=("Frameworks and SDK bundles", "Privacy manifests"),
    what="Recognises the SDKs on Apple's list of commonly used third-party SDKs, as embedded "
    "frameworks or as resource bundles named after them, and checks that each copy (in the app, "
    "an extension, an App Clip or a Watch app) ships a privacy manifest. A listed SDK that now "
    "ships under another name (hermes as hermesvm, Charts as DGCharts) is recognised by the "
    "new name.",
    why="Apple requires a listed SDK's privacy manifest (and a signature for binary SDKs) in "
    "new apps and in updates that add the SDK; App Store Connect refuses those uploads "
    "(ITMS-91061). An update to an app that already shipped the SDK is not refused, so this is "
    "a note: the build can't show whether the app is new or the SDK newly added. With "
    "`--new-app` it is a blocker.",
    fix="Update the SDK to a version that includes `PrivacyInfo.xcprivacy`.",
    example="""NOTE: review once

  Kingfisher is on Apple's list but ships without a privacy manifest (Kingfisher_Kingfisher.bundle).  [sdk-manifests]
    App Store Connect refuses this if the app is new or this update adds Kingfisher (ITMS-91061).""",
    limitations=(
        "A static SDK is recognised only if it ships a resource bundle named after it. An SDK "
        "merged into another framework is not recognised.",
        "Apple's rule also covers SDKs that repackage a listed one. Only the renames in "
        "readytoship's rule data are recognised, not other repackaged copies.",
        "Whether the app is new or the update adds the SDK can't be told from the build, so a "
        "missing manifest is a note, not a blocker.",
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
        """Each copy of an SDK is judged on its own: a copy with a manifest in a Watch app
        doesn't cover one without in the app. Within one app, extension or nested app, a
        framework and a resource bundle of the same SDK count together."""
        rule = ctx.rule("ios.privacy")
        source: str = rule["sdk_source"]
        # The name an SDK ships under -> its name on Apple's list. The rule covers "any SDKs
        # that repackage those on the list", so a listed SDK under a new name still counts.
        aliases: Mapping[str, str] = rule.get("sdk_aliases", {})
        listed = {name: name for name in rule["sdks"]} | dict(aliases)
        known = set(listed)
        hosts = {b.path for b in app.bundles if b.kind in ("extension", "nested-app") and b.path}
        # (container, sdk) -> (where, has manifest); container "" is the app
        found: dict[tuple[str, str], tuple[str, bool]] = {}
        for bundle in app.bundles:
            if bundle.kind == "framework" and bundle.name in listed:
                found[(bundle.host, bundle.name)] = (bundle.path, bool(bundle.manifests))
        for resources in app.resource_bundles:
            sdk = resources.sdk_name(known)
            if sdk is not None:
                container = _container(resources.path, hosts)
                where, had = found.get((container, sdk), (resources.path, False))
                found[(container, sdk)] = (where, had or resources.has_manifest)
        # A framework is the SDK, and so is a Swift package's bundle (Kingfisher_Kingfisher).
        # Another resource bundle only has a similar name: Charts.bundle can be the app's own.
        certain = {(b.host, b.name) for b in app.bundles if b.kind == "framework"} | {
            (_container(r.path, hosts), sdk)
            for r in app.resource_bundles
            if (sdk := r.sdk_name(known)) is not None and r.name == f"{sdk}_{sdk}.bundle"
        }
        if not found:
            return [
                Finding(
                    self.info.id, Level.OK, "app", "No SDK from Apple's list found.", source=source
                )
            ]
        missing = sorted(
            (sdk, container, where) for (container, sdk), (where, has) in found.items() if not has
        )
        if not missing:
            names = sorted({sdk for _, sdk in found})
            return [
                Finding(
                    self.info.id,
                    Level.OK,
                    "app",
                    f"{len(names)} SDK{'s' if len(names) != 1 else ''} from Apple's "
                    f"list, each with a privacy manifest: {', '.join(names)}.",
                    source=source,
                )
            ]
        return [
            Finding(
                self.info.id,
                Level.BLOCKER if ctx.new_app and (container, sdk) in certain else Level.NOTE,
                subject=f"sdk:{sdk}" if not container else f"{container}:sdk:{sdk}",
                title=f"{sdk} is on Apple's list{_as(sdk, listed)} but ships without a privacy "
                f"manifest ({where}).",
                detail=f"App Store Connect refuses this if the app is new or this update adds "
                f"{sdk} (ITMS-91061); binary SDKs also need a signature. Updates to an app "
                "that already shipped it are accepted."
                + (
                    " Apple's rule covers SDKs that repackage one on its list."
                    if listed[sdk] != sdk
                    else ""
                ),
                evidence=(Evidence("bundle", f"{where} has no PrivacyInfo.xcprivacy", where),),
                fix=f"Update {sdk} to a version that includes PrivacyInfo.xcprivacy.",
                owner=f"sdk:{sdk}",
                source=source,
            )
            for sdk, container, where in missing
        ]


def _as(sdk: str, listed: Mapping[str, str]) -> str:
    """ " as Charts" for an SDK that ships under a newer name than the one on Apple's list."""
    return f" as {listed[sdk]}" if listed[sdk] != sdk else ""


def _container(path: str, hosts: set[str]) -> str:
    """The innermost extension or nested app that holds a path ("" for the app itself), found
    by walking up the path, so the work doesn't grow with the number of extensions."""
    end = len(path)
    while (end := path.rfind("/", 0, end)) > 0:
        if path[:end] in hosts:
            return path[:end]
    return ""
