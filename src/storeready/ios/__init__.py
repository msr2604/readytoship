"""iOS: reads .ipa files and .app folders and checks them against App Store rules."""

from storeready.core import Platform, PlatformSupport
from storeready.ios.checks import CHECKS
from storeready.ios.load import load

SUPPORT = PlatformSupport(
    platform=Platform.IOS,
    suffixes=frozenset({".ipa", ".app"}),
    load=load,
    checks=CHECKS,
)

__all__ = ["SUPPORT"]
