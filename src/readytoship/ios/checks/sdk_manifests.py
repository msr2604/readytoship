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
    "ships under another name (Charts as DGCharts, sqflite as sqflite_darwin, wakelock as "
    "wakelock_plus) is recognised by the new name. React Native's JavaScript engine "
    "(`hermes.framework`, `hermesvm.framework`) is not reported: the hermes on Apple's list is "
    "Imgur's SDK, which ships as `Hermes.framework`. A framework's manifest counts when it is at "
    "the framework's root or in a resource bundle whose name holds the SDK's name or says "
    "privacy: App Store Connect refused wakelock_plus 1.2.1, whose only manifest was in "
    "`thermal.bundle`.",
    why="Apple requires a listed SDK's privacy manifest (and a signature for binary SDKs) in "
    "new apps and in updates that add the SDK; App Store Connect refuses those uploads "
    "(ITMS-91061). Apple's page states the rule for those two cases only, and refused builds "
    "seen so far don't show whether they were one of them, so an update to an app that already "
    "shipped the SDK is taken as accepted. The build can't show whether the app is new or the SDK newly added, so "
    "this is a note; with `--new-app` it is a blocker.",
    fix="Update the SDK to a version that includes `PrivacyInfo.xcprivacy`.",
    example="""NOTE: review once

  Kingfisher is on Apple's list but ships without a privacy manifest (Kingfisher_Kingfisher.bundle).  [sdk-manifests]
    App Store Connect refuses this if the app is new or this update adds Kingfisher (ITMS-91061).""",
    limitations=(
        "A static SDK is recognised only if it ships a resource bundle named after it. An SDK "
        "merged into another framework is not recognised.",
        "An SDK is recognised by its name alone. Another product that ships under a listed "
        "SDK's name is reported as that SDK; only the ones in readytoship's rule data (React "
        "Native's hermes) are left out.",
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
        # A listed name that another product ships under is not matched: Apple's "hermes" is
        # Imgur's SDK (developer.apple.com/forums/thread/759394), and hermes.framework is React
        # Native's JavaScript engine.
        namesakes = frozenset[str](rule.get("sdk_namesakes", ()))
        listed = {name: name for name in rule["sdks"] if name not in namesakes} | dict(aliases)
        known = set(listed)
        hosts = {b.path for b in app.bundles if b.kind in ("extension", "nested-app") and b.path}
        # (container, sdk) -> (where, has manifest); container "" is the app
        found: dict[tuple[str, str], tuple[str, bool]] = {}
        # A framework's manifest in a resource bundle named after something else: (container,
        # sdk) -> that bundle's path.
        stray: dict[tuple[str, str], str] = {}
        for bundle in app.bundles:
            if bundle.kind == "framework" and bundle.name in listed:
                sdk_names = (bundle.name, listed[bundle.name])
                own = [m for m in bundle.manifests if _counts(m.path, bundle.path, sdk_names)]
                found[(bundle.host, bundle.name)] = (bundle.path, bool(own))
                if bundle.manifests and not own:
                    stray[(bundle.host, bundle.name)] = bundle.manifests[0].path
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
        mislaid = {
            key: f" Its only privacy manifest is {path}, in a bundle not named after {key[1]}: "
            "App Store Connect refused wakelock_plus 1.2.1, whose manifest was in thermal.bundle, "
            "for this."
            for key, path in stray.items()
        }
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
                )
                + mislaid.get((container, sdk), ""),
                evidence=(Evidence("bundle", f"{where} has no PrivacyInfo.xcprivacy", where),),
                fix=f"Update {sdk} to a version that includes PrivacyInfo.xcprivacy.",
                owner=f"sdk:{sdk}",
                source=source,
            )
            for sdk, container, where in missing
        ]


def _counts(path: str, framework: str, names: tuple[str, ...]) -> bool:
    """Whether a manifest in a framework counts as the SDK's own: at the framework's root, or
    in a resource bundle whose name holds the SDK's or says privacy (device_info_plus_privacy,
    CapacitorCordova in Cordova.framework, FirebaseCore_Privacy). App Store Connect refused wakelock_plus 1.2.1 (ITMS-91061)
    although it shipped a manifest in thermal.bundle; wakelock_plus 1.2.9 renamed that bundle
    to wakelock_plus_privacy ("fixed resource bundle name in podspec", its changelog) and was
    accepted (github.com/RODRIKETU/brmview/pull/43)."""
    rest = path.removeprefix(f"{framework}/")
    if "/" not in rest:
        return True
    stem = rest.split("/", 1)[0].removesuffix(".bundle").lower()
    return "privacy" in stem or any(name.lower() in stem for name in names)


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
