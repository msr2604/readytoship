"""iOS: reads .ipa files, .app folders and zips of them, and checks them against App Store rules."""

from readytoship.core import Platform, PlatformSupport
from readytoship.ios.checks import CHECKS
from readytoship.ios.load import load

SUPPORT = PlatformSupport(
    platform=Platform.IOS,
    suffixes=frozenset({".ipa", ".app", ".zip"}),
    load=load,
    checks=CHECKS,
)

__all__ = ["SUPPORT"]
