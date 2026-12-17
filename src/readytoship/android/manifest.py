"""Turns a parsed manifest element tree (binary XML from an APK, or protobuf XML from an AAB)
into the model's Manifest."""

from __future__ import annotations

from readytoship.android.formats import axml
from readytoship.android.model import (
    REFERENCE,
    RESIZE_OPT_OUT,
    Activity,
    Component,
    FormFactor,
    Manifest,
    Permission,
    Provider,
    Service,
)

# android:screenOrientation enum values (from the platform's attrs).
ORIENTATIONS = {
    -1: "unspecified",
    0: "landscape",
    1: "portrait",
    2: "user",
    3: "behind",
    4: "sensor",
    5: "nosensor",
    6: "sensorLandscape",
    7: "sensorPortrait",
    8: "reverseLandscape",
    9: "reversePortrait",
    10: "fullSensor",
    11: "userLandscape",
    12: "userPortrait",
    13: "fullUser",
    14: "locked",
}

# android:foregroundServiceType flag values, as aapt2 from build-tools 36 lists them.
FOREGROUND_SERVICE_TYPES = {
    0x1: "dataSync",
    0x2: "mediaPlayback",
    0x4: "phoneCall",
    0x8: "location",
    0x10: "connectedDevice",
    0x20: "mediaProjection",
    0x40: "camera",
    0x80: "microphone",
    0x100: "health",
    0x200: "remoteMessaging",
    0x400: "systemExempted",
    0x800: "shortService",
    0x2000: "mediaProcessing",
    0x40000000: "specialUse",
}
SPECIAL_USE_SUBTYPE = "android.app.PROPERTY_SPECIAL_USE_FGS_SUBTYPE"

# <uses-feature> names Google Play uses to tell form factors apart.
FORM_FACTOR_FEATURES = {
    "android.hardware.type.watch": FormFactor.WEAR,
    "android.software.leanback": FormFactor.TV,
    "android.hardware.type.automotive": FormFactor.AUTOMOTIVE,
    # Apps for the Android XR track require one of these (developer.android.com/develop/xr).
    "android.software.xr.api.spatial": FormFactor.XR,
    "android.software.xr.api.openxr": FormFactor.XR,
}


# What puts an activity on a launcher: phones and tablets, or Android TV's home screen.
LAUNCHER_CATEGORIES = frozenset(
    {"android.intent.category.LAUNCHER", "android.intent.category.LEANBACK_LAUNCHER"}
)


def from_tree(root: axml.Element) -> Manifest:
    if root.tag != "manifest":
        raise axml.AxmlError(f"root is <{root.tag}>, not <manifest>")
    package = _str(root, "package") or "?"
    uses_sdk = root.find("uses-sdk")
    min_sdk = _int(uses_sdk, "minSdkVersion")
    target_value = _value(uses_sdk, "targetSdkVersion")
    target_is_reference = target_value is not None and target_value.is_reference
    target_sdk = None if target_is_reference else _int(uses_sdk, "targetSdkVersion")
    # A preview SDK sets its codename ("CinnamonBun"), which must not fall back to minSdk.
    raw = (
        target_value.as_str()
        if target_value is not None and not target_is_reference and target_sdk is None
        else None
    )
    codename = raw.strip() if raw and raw.strip()[:1].isalpha() else None
    if target_sdk is None and not target_is_reference and not codename:
        target_sdk = min_sdk  # Android's own default

    app = root.find("application")
    category = app.attrs.get("appCategory") if app else None
    app_theme = _ref(app, "theme")
    # A launcher can be declared on an <activity-alias> that points at the real activity.
    alias_launchers = {
        _full(_str(alias, "targetActivity") or "", package)
        for alias in (app.find_all("activity-alias") if app else [])
        if _is_launcher(alias)
    }
    activities = tuple(
        _activity(el, package, _bool(app, "resizeableActivity"), alias_launchers)
        for el in (app.find_all("activity") if app else [])
    )
    form_factor = _form_factor(root)
    by_reference = _by_reference(
        app, "debuggable", "usesCleartextTraffic", "testOnly", "resizeableActivity"
    )
    if app is not None and _opt_out_by_reference(app):
        by_reference += (RESIZE_OPT_OUT,)
    if form_factor is None:
        by_reference += ("required",)
    return Manifest(
        package=package,
        version_name=_str(root, "versionName") or "",
        split=_str(root, "split"),
        min_sdk=min_sdk,
        target_sdk=target_sdk,
        target_sdk_is_reference=target_is_reference,
        is_game=category is not None and category.as_int() == axml.APP_CATEGORY_GAME,
        form_factor=form_factor or FormFactor.PHONE,
        app_opts_out_of_resize=bool(app and _has_opt_out(app)),
        app_theme=app_theme,
        activities=activities,
        permissions=tuple(
            Permission(_str(el, "name") or "?", _int(el, "maxSdkVersion"))
            for tag in ("uses-permission", "uses-permission-sdk-23")
            for el in root.find_all(tag)
        ),
        services=tuple(_service(el, package) for el in (app.find_all("service") if app else [])),
        app_class=_full(name, package) if app and (name := _str(app, "name")) else None,
        target_sdk_codename=codename,
        is_split_required=_bool(root, "isSplitRequired") is True,
        required_split_types=tuple(
            t.strip() for t in (_str(root, "requiredSplitTypes") or "").split(",") if t.strip()
        ),
        debuggable=_bool(app, "debuggable"),
        uses_cleartext_traffic=_bool(app, "usesCleartextTraffic"),
        has_network_security_config=app is not None and "networkSecurityConfig" in app.attrs,
        providers=tuple(_provider(el, package) for el in (app.find_all("provider") if app else [])),
        test_only=_bool(app, "testOnly"),
        max_sdk=_int(uses_sdk, "maxSdkVersion"),
        by_reference=by_reference,
        unexported=_unexported(app, package),
        billing_versions=_billing_versions(app),
        queried_actions=frozenset(
            name
            for queries in root.find_all("queries")
            for intent in queries.find_all("intent")
            for action in intent.find_all("action")
            if (name := _str(action, "name"))
        ),
        wear_markers=_wear_markers(app),
    )


COMPONENTS = ("activity", "activity-alias", "service", "receiver")
BILLING_VERSION = "com.google.android.play.billingclient.version"


def _unexported(app: axml.Element | None, package: str) -> tuple[Component, ...]:
    """A value set through a resource reference still counts as set. Android ignores an intent
    filter with no <action>, except on a service."""
    if app is None:
        return ()
    return tuple(
        Component(tag, _full(_str(el, "name") or "?", package))
        for tag in COMPONENTS
        for el in app.find_all(tag)
        if "exported" not in el.attrs
        and any(
            tag == "service" or intent.find("action") is not None
            for intent in el.find_all("intent-filter")
        )
    )


def _billing_versions(app: axml.Element | None) -> tuple[str, ...]:
    found = []
    for el in app.find_all("meta-data") if app is not None else []:
        if _str(el, "name") == BILLING_VERSION:
            number = _int(el, "value")
            found.append(_str(el, "value") or ("" if number is None else str(number)))
    return tuple(found)


# What a Wear OS app declares inside <application>: the standalone setting Google requires
# of watch apps, and the Wear SDK libraries.
WEAR_STANDALONE = "com.google.android.wearable.standalone"
WEAR_LIBRARIES = frozenset({"com.google.android.wearable", "wear-sdk"})


def _wear_markers(app: axml.Element | None) -> tuple[str, ...]:
    if app is None:
        return ()
    found = [
        f"meta-data {WEAR_STANDALONE}"
        for el in app.find_all("meta-data")
        if _str(el, "name") == WEAR_STANDALONE
    ]
    found += [
        f"uses-library {name}"
        for el in app.find_all("uses-library")
        if (name := _str(el, "name")) in WEAR_LIBRARIES
    ]
    return tuple(dict.fromkeys(found))


# FileProvider classes; apps may also subclass them under their own name.
FILE_PROVIDERS = frozenset(
    {"androidx.core.content.FileProvider", "android.support.v4.content.FileProvider"}
)
FILE_PROVIDER_PATHS = "android.support.FILE_PROVIDER_PATHS"


def _provider(el: axml.Element, package: str) -> Provider:
    name = _full(_str(el, "name") or "?", package)
    return Provider(
        name=name,
        exported=_bool(el, "exported"),
        is_file_provider=name in FILE_PROVIDERS
        or any(_str(m, "name") == FILE_PROVIDER_PATHS for m in el.find_all("meta-data")),
    )


def _service(el: axml.Element, package: str) -> Service:
    value = el.attrs.get("foregroundServiceType")
    flags = value.as_int() if value is not None and not value.is_reference else None
    types = (
        None
        if flags is None
        else tuple(name for bit, name in FOREGROUND_SERVICE_TYPES.items() if flags & bit)
    )
    return Service(
        name=_full(_str(el, "name") or "?", package),
        foreground_types=types,
        special_use_subtype=any(
            _str(p, "name") == SPECIAL_USE_SUBTYPE for p in el.find_all("property")
        ),
        permission=_str(el, "permission"),
        types_by_reference=value is not None and value.is_reference,
        unknown_types=(flags or 0) & 0xFFFFFFFF & ~sum(FOREGROUND_SERVICE_TYPES),
    )


def _form_factor(root: axml.Element) -> FormFactor | None:
    """The form factor a <uses-feature> declares, FormFactor.PHONE when none does. A feature
    whose android:required is set through an unresolved reference doesn't count, and without
    another one the result is None: the caller judges the app as a phone app, whose rules are
    the strictest, rather than give it a watch's or a TV's on a value it couldn't read."""
    unknown = False
    for feature in root.find_all("uses-feature"):
        name = _str(feature, "name")
        if name not in FORM_FACTOR_FEATURES:
            continue
        if _by_reference(feature, "required"):
            unknown = True
        elif _bool(feature, "required") is not False:
            return FORM_FACTOR_FEATURES[name]
    return None if unknown else FormFactor.PHONE


def _full(name: str, package: str) -> str:
    return package + name if name.startswith(".") else name


def _activity(
    el: axml.Element, package: str, app_resizeable: bool | None, alias_launchers: set[str]
) -> Activity:
    name = _full(_str(el, "name") or "?", package)
    orientation = None
    value = el.attrs.get("screenOrientation")
    if value is not None:
        code = value.as_int()
        if code is not None:
            orientation = ORIENTATIONS.get(code, str(code))
        elif value.is_reference:
            orientation = REFERENCE
    resizeable = _bool(el, "resizeableActivity")
    return Activity(
        name=name,
        is_launcher=_is_launcher(el) or name in alias_launchers,
        orientation=orientation,
        resizeable=resizeable if resizeable is not None else app_resizeable,
        min_aspect=_float(el, "minAspectRatio"),
        max_aspect=_float(el, "maxAspectRatio"),
        opts_out_of_resize=_has_opt_out(el),
        theme=_ref(el, "theme"),
        by_reference=_by_reference(el, "resizeableActivity", "minAspectRatio", "maxAspectRatio")
        + ((RESIZE_OPT_OUT,) if _opt_out_by_reference(el) else ()),
    )


def _is_launcher(el: axml.Element) -> bool:
    for intent in el.find_all("intent-filter"):
        actions = {_str(a, "name") for a in intent.find_all("action")}
        categories = {_str(c, "name") for c in intent.find_all("category")}
        if "android.intent.action.MAIN" in actions and categories & LAUNCHER_CATEGORIES:
            return True
    return False


def _has_opt_out(el: axml.Element) -> bool:
    return any(
        _str(p, "name") == RESIZE_OPT_OUT and _bool(p, "value") is True
        for p in el.find_all("property")
    )


def _opt_out_by_reference(el: axml.Element) -> bool:
    return any(
        _str(p, "name") == RESIZE_OPT_OUT and _by_reference(p, "value")
        for p in el.find_all("property")
    )


def _by_reference(el: axml.Element | None, *names: str) -> tuple[str, ...]:
    """Which of these attributes are set through a resource reference. The loader replaces
    the references it can resolve (to a bool resource), so these are the ones it couldn't,
    and their values aren't known."""
    return tuple(n for n in names if (v := _value(el, n)) is not None and v.is_reference)


def _value(el: axml.Element | None, name: str) -> axml.Value | None:
    return el.attrs.get(name) if el is not None else None


def _str(el: axml.Element | None, name: str) -> str | None:
    value = _value(el, name)
    return value.as_str() if value else None


def _int(el: axml.Element | None, name: str) -> int | None:
    value = _value(el, name)
    return value.as_int() if value else None


def _bool(el: axml.Element | None, name: str) -> bool | None:
    value = _value(el, name)
    return value.as_bool() if value else None


def _float(el: axml.Element | None, name: str) -> float | None:
    value = _value(el, name)
    return value.as_float() if value else None


def _ref(el: axml.Element | None, name: str) -> int | None:
    value = _value(el, name)
    return value.data if value is not None and value.is_reference else None
