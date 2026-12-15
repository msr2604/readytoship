"""Android: reads APKs and App Bundles and checks them against Google Play and Android rules."""

from readytoship.android.checks import CHECKS
from readytoship.android.load import load
from readytoship.android.origins import tracer
from readytoship.core import Platform, PlatformSupport

SUPPORT = PlatformSupport(
    platform=Platform.ANDROID,
    suffixes=frozenset({".apk", ".aab"}),
    load=load,
    checks=CHECKS,
    trace=tracer,
)

__all__ = ["SUPPORT"]
