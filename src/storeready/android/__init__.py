"""Android: reads APKs and App Bundles and checks them against Google Play and Android rules."""

from storeready.android.checks import CHECKS
from storeready.android.load import load
from storeready.core import Platform, PlatformSupport

SUPPORT = PlatformSupport(
    platform=Platform.ANDROID,
    suffixes=frozenset({".apk", ".aab"}),
    load=load,
    checks=CHECKS,
)

__all__ = ["SUPPORT"]
