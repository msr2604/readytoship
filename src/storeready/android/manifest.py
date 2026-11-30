"""The parts of an Android manifest the rule checks need."""

from __future__ import annotations

from dataclasses import dataclass

from storeready.android import axml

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

# Values Android 16 ignores on large screens for apps that target API 36+.
LOCKED_ORIENTATIONS = frozenset(
    {
        "portrait",
        "landscape",
        "reversePortrait",
        "reverseLandscape",
        "sensorPortrait",
        "sensorLandscape",
        "userPortrait",
        "userLandscape",
    }
)

RESIZE_OPT_OUT = "android.window.PROPERTY_COMPAT_ALLOW_RESTRICTED_RESIZABILITY"


@dataclass(frozen=True)
class Activity:
    name: str
    is_launcher: bool
    orientation: str | None
    resizeable: bool | None
    min_aspect: float | None
    max_aspect: float | None
    opts_out_of_resize: bool

    @property
    def restrictions(self) -> list[str]:
        """The manifest restrictions large screens ignore at API 36+."""
        found = []
        if self.orientation in LOCKED_ORIENTATIONS:
            found.append(f'screenOrientation="{self.orientation}"')
        if self.resizeable is False:
            found.append('resizeableActivity="false"')
        if self.min_aspect is not None:
            found.append(f'minAspectRatio="{self.min_aspect:g}"')
        if self.max_aspect is not None:
            found.append(f'maxAspectRatio="{self.max_aspect:g}"')
        return found


@dataclass(frozen=True)
class Manifest:
    package: str
    split: str | None  # set on split APKs (e.g. "config.arm64_v8a"), None on the base
    min_sdk: int | None
    target_sdk: int | None
    is_game: bool
    app_resizeable: bool | None
    app_opts_out_of_resize: bool
    activities: tuple[Activity, ...]


def read(data: bytes) -> Manifest:
    root = axml.parse(data)
    if root.tag != "manifest":
        raise axml.AxmlError(f"root is <{root.tag}>, not <manifest>")
    package = _str(root, "package") or "?"
    split = _str(root, "split")

    uses_sdk = root.find("uses-sdk")
    min_sdk = _int(uses_sdk, "minSdkVersion") if uses_sdk else None
    target_sdk = _int(uses_sdk, "targetSdkVersion") if uses_sdk else None
    if target_sdk is None:
        target_sdk = min_sdk  # Android's own default

    app = root.find("application")
    if app is None:
        return Manifest(package, split, min_sdk, target_sdk, False, None, False, ())

    category = app.attrs.get("appCategory")
    is_game = category is not None and category.as_int() == axml.APP_CATEGORY_GAME
    app_resizeable = _bool(app, "resizeableActivity")
    activities = tuple(_activity(el, package, app_resizeable) for el in app.find_all("activity"))
    return Manifest(
        package=package,
        split=split,
        min_sdk=min_sdk,
        target_sdk=target_sdk,
        is_game=is_game,
        app_resizeable=app_resizeable,
        app_opts_out_of_resize=_has_opt_out(app),
        activities=activities,
    )


def _activity(el: axml.Element, package: str, app_resizeable: bool | None) -> Activity:
    name = _str(el, "name") or "?"
    if name.startswith("."):
        name = package + name
    orientation_value = el.attrs.get("screenOrientation")
    orientation = None
    if orientation_value is not None:
        code = orientation_value.as_int()
        if code is not None:
            orientation = ORIENTATIONS.get(code, str(code))
        elif orientation_value.is_reference:
            orientation = "(resource reference)"
    resizeable = _bool(el, "resizeableActivity")
    return Activity(
        name=name,
        is_launcher=_is_launcher(el),
        orientation=orientation,
        resizeable=resizeable if resizeable is not None else app_resizeable,
        min_aspect=_float(el, "minAspectRatio"),
        max_aspect=_float(el, "maxAspectRatio"),
        opts_out_of_resize=_has_opt_out(el),
    )


def _is_launcher(el: axml.Element) -> bool:
    for intent in el.find_all("intent-filter"):
        actions = {_str(a, "name") for a in intent.find_all("action")}
        categories = {_str(c, "name") for c in intent.find_all("category")}
        if (
            "android.intent.action.MAIN" in actions
            and "android.intent.category.LAUNCHER" in categories
        ):
            return True
    return False


def _has_opt_out(el: axml.Element) -> bool:
    for prop in el.find_all("property"):
        if _str(prop, "name") == RESIZE_OPT_OUT:
            return _bool(prop, "value") is True
    return False


def _str(el: axml.Element | None, name: str) -> str | None:
    value = el.attrs.get(name) if el else None
    return value.as_str() if value else None


def _int(el: axml.Element | None, name: str) -> int | None:
    value = el.attrs.get(name) if el else None
    return value.as_int() if value else None


def _bool(el: axml.Element | None, name: str) -> bool | None:
    value = el.attrs.get(name) if el else None
    return value.as_bool() if value else None


def _float(el: axml.Element | None, name: str) -> float | None:
    value = el.attrs.get(name) if el else None
    return value.as_float() if value else None
