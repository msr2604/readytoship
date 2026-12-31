"""The app-icon and ipad-orientations checks, and the Assets.car reader behind app-icon. Both
kinds of refusal were found in public apps by readytoship's recall study."""

from __future__ import annotations

import contextlib
import random
from collections.abc import Callable
from pathlib import Path

import pytest

from ios_helpers import app_files, assets_car, info, write_app
from readytoship.core import UNCHECKED, Context, Level
from readytoship.ios.checks import AppIcon, IpadOrientations
from readytoship.ios.formats import car
from readytoship.ios.load import load
from readytoship.ios.model import IosApp

Ctx = Callable[..., Context]
ICONS = {"CFBundleIcons": {"CFBundlePrimaryIcon": {"CFBundleIconName": "AppIcon"}}}
Rendition = tuple[str, int, bool | None, int, str]
FOUR = [
    "UIInterfaceOrientationPortrait",
    "UIInterfaceOrientationPortraitUpsideDown",
    "UIInterfaceOrientationLandscapeLeft",
    "UIInterfaceOrientationLandscapeRight",
]


def _app(tmp_path: Path, files: dict[str, bytes], **plist: object) -> IosApp:
    return load([write_app(tmp_path / "Example.app", app_files(info(**plist), files))])


def _icon_app(tmp_path: Path, *renditions: Rendition) -> IosApp:
    return _app(tmp_path, {"Assets.car": assets_car(*renditions)}, **ICONS)


# --- Assets.car -----------------------------------------------------------------------------


def test_the_reader_finds_each_named_assets_images() -> None:
    data = assets_car(
        ("AppIcon", 1024, False, 0, "icon-1024.png"),
        ("AppIcon", 1024, False, 1, "icon-dark.png"),
        ("AppIcon", 120, None, 0, "icon-60@2x.png"),
        ("Logo", 512, True, 0, "logo.png"),
    )
    found = car.renditions(data, frozenset({"AppIcon"}))
    assert [(r.file, r.width, r.opaque, r.appearance) for r in found] == [
        ("icon-1024.png", 1024, False, 0),
        ("icon-dark.png", 1024, False, 1),
        ("icon-60@2x.png", 120, None, 0),
    ]
    assert {r.name for r in car.renditions(data)} == {"AppIcon", "Logo"}
    assert found[0].pixel_format == "ARGB" and found[0].idiom == "marketing"


def test_a_broken_catalog_raises_only_car_error() -> None:
    data = assets_car(("AppIcon", 1024, True, 0, "a.png"), ("AppIcon", 1024, False, 0, "b.png"))
    rng = random.Random(7)
    cuts = [data[:n] for n in range(0, len(data), 7)]
    flips = []
    for _ in range(300):
        b = bytearray(data)
        b[rng.randrange(len(b))] = rng.randrange(256)
        flips.append(bytes(b))
    for broken in (b"", b"not a catalog", *cuts, *flips):
        with contextlib.suppress(car.CarError):
            car.renditions(broken)


# --- app-icon --------------------------------------------------------------------------------


def test_a_large_icon_with_an_alpha_channel_is_a_blocker(tmp_path: Path, ctx: Ctx) -> None:
    """ITMS-90717 (github.com/yattee/yattee/pull/755): refused even when every pixel is
    opaque, as long as the image has an alpha channel."""
    app = _icon_app(tmp_path, ("AppIcon", 1024, False, 0, "Icon-App-1024x1024@1x.png"))
    (f,) = AppIcon().run(app, ctx())
    assert f.level is Level.BLOCKER and "90717" in f.title
    assert "Icon-App-1024x1024@1x.png" in f.evidence[0].detail


@pytest.mark.parametrize(
    "renditions",
    [
        [("AppIcon", 1024, True, 0, "icon.png")],
        # dark and tinted variants are transparent by design
        [("AppIcon", 1024, True, 0, "icon.png"), ("AppIcon", 1024, False, 1, "dark.png")],
        # another asset with alpha is not the app icon
        [("AppIcon", 1024, True, 0, "icon.png"), ("Logo", 1024, False, 0, "logo.png")],
        # small icons, packed: opacity unknown
        [("AppIcon", 1024, True, 0, "icon.png"), ("AppIcon", 120, None, 0, "icon-60.png")],
    ],
)
def test_an_opaque_large_icon_passes(tmp_path: Path, ctx: Ctx, renditions: list[Rendition]) -> None:
    (f,) = AppIcon().run(_icon_app(tmp_path, *renditions), ctx())
    assert f.level is Level.OK and "no alpha" in f.title


def test_the_icon_set_info_plist_names_is_the_one_checked(tmp_path: Path, ctx: Ctx) -> None:
    files = {"Assets.car": assets_car(("Brand", 1024, False, 0, "b.png"))}
    named = {"CFBundleIcons": {"CFBundlePrimaryIcon": {"CFBundleIconName": "Brand"}}}
    (f,) = AppIcon().run(_app(tmp_path / "a", files, **named), ctx())
    assert f.level is Level.BLOCKER
    (f,) = AppIcon().run(_app(tmp_path / "b", files, **ICONS), ctx())
    assert f.level is Level.NOTE and f.tags == (UNCHECKED,)  # it has no AppIcon to look at


def test_an_icon_that_doesnt_say_is_not_checked(tmp_path: Path, ctx: Ctx) -> None:
    unknown = _icon_app(tmp_path / "a", ("AppIcon", 1024, None, 0, "icon.png"))
    small = _icon_app(tmp_path / "b", ("AppIcon", 120, True, 0, "icon-60@2x.png"))
    for app in (unknown, small):
        (f,) = AppIcon().run(app, ctx())
        assert f.level is Level.NOTE and f.tags == (UNCHECKED,)


def test_an_app_without_an_icon_catalog_is_not_judged(tmp_path: Path, ctx: Ctx) -> None:
    (f,) = AppIcon().run(_app(tmp_path / "a", {}, **ICONS), ctx())
    assert f.level is Level.OK and "no large icon" in f.title
    no_name = {"Assets.car": assets_car(("AppIcon", 1024, False, 0, "i.png"))}
    (f,) = AppIcon().run(_app(tmp_path / "b", no_name), ctx())
    assert f.level is Level.OK and "no large icon" in f.title


def test_an_unreadable_catalog_is_a_note(tmp_path: Path, ctx: Ctx) -> None:
    (f,) = AppIcon().run(_app(tmp_path, {"Assets.car": b"BOMStore" + b"\0" * 40}, **ICONS), ctx())
    assert f.level is Level.NOTE and f.detail.startswith("Assets.car")


# --- ipad-orientations --------------------------------------------------------------------


def test_an_ipad_app_without_orientations_is_a_blocker(tmp_path: Path, ctx: Ctx) -> None:
    """ITMS-90474: "No orientations were specified ... To support iPad multitasking, specify
    all four orientations" (github.com/ericdalling/cpap-sync-ios/pull/32)."""
    (f,) = IpadOrientations().run(_app(tmp_path, {}), ctx())
    assert f.level is Level.BLOCKER and "no orientations" in f.title and "90474" in f.title


def test_a_portrait_only_ipad_app_is_a_blocker(tmp_path: Path, ctx: Ctx) -> None:
    """github.com/Bayon-Labs/typer/pull/161: iPad family, portrait only."""
    app = _app(tmp_path, {}, UISupportedInterfaceOrientations=FOUR[:1])
    (f,) = IpadOrientations().run(app, ctx())
    assert f.level is Level.BLOCKER and "1 of the 4" in f.title
    assert "LandscapeLeft" in f.detail


@pytest.mark.parametrize(
    "plist",
    [
        {"UISupportedInterfaceOrientations": FOUR},
        # the iPad list wins; the iPhone one can stay portrait
        {
            "UISupportedInterfaceOrientations": FOUR[:1],
            "UISupportedInterfaceOrientations~ipad": FOUR,
        },
        # opted out of multitasking
        {"UISupportedInterfaceOrientations": FOUR[:1], "UIRequiresFullScreen": True},
        {"UIRequiresFullScreen~ipad": True},
        # not on iPad
        {"UIDeviceFamily": [1]},
        {"UIDeviceFamily": [1, 2], "DTSDKName": "appletvos26.0"},
    ],
)
def test_these_ipad_setups_pass(tmp_path: Path, ctx: Ctx, plist: dict[str, object]) -> None:
    (f,) = IpadOrientations().run(_app(tmp_path, {}, **plist), ctx())
    assert f.level is Level.OK


def test_an_iphone_only_list_doesnt_count_for_ipad(tmp_path: Path, ctx: Ctx) -> None:
    app = _app(
        tmp_path,
        {},
        **{
            "UISupportedInterfaceOrientations~iphone": FOUR,
            "UISupportedInterfaceOrientations": FOUR[:2],
        },
    )
    (f,) = IpadOrientations().run(app, ctx())
    assert f.level is Level.BLOCKER and "2 of the 4" in f.title
