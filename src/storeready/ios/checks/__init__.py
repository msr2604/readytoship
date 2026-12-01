"""iOS checks: one module per store rule, each implementing core.Check[IosApp]."""

from storeready.ios.checks.ipad_multitasking import IpadMultitasking
from storeready.ios.checks.liquid_glass import LiquidGlass
from storeready.ios.checks.privacy_manifest import PrivacyManifest
from storeready.ios.checks.privacy_reasons import PrivacyReasons
from storeready.ios.checks.sdk_manifests import SdkManifests
from storeready.ios.checks.upload_settings import UploadSettings
from storeready.ios.checks.usage_descriptions import UsageDescriptions
from storeready.ios.checks.xcode_sdk import XcodeSdk

CHECKS = (
    XcodeSdk(),
    UploadSettings(),
    UsageDescriptions(),
    PrivacyManifest(),
    PrivacyReasons(),
    SdkManifests(),
    LiquidGlass(),
    IpadMultitasking(),
)

__all__ = [
    "CHECKS",
    "IpadMultitasking",
    "LiquidGlass",
    "PrivacyManifest",
    "PrivacyReasons",
    "SdkManifests",
    "UploadSettings",
    "UsageDescriptions",
    "XcodeSdk",
]
