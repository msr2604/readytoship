"""iOS checks: one module per store rule, each implementing core.Check[IosApp]."""

from readytoship.ios.checks.app_icon import AppIcon
from readytoship.ios.checks.ipad_multitasking import IpadMultitasking
from readytoship.ios.checks.ipad_orientations import IpadOrientations
from readytoship.ios.checks.liquid_glass import LiquidGlass
from readytoship.ios.checks.privacy_manifest import PrivacyManifest
from readytoship.ios.checks.privacy_reasons import PrivacyReasons
from readytoship.ios.checks.sdk_manifests import SdkManifests
from readytoship.ios.checks.uiwebview import UIWebViewUse
from readytoship.ios.checks.upload_settings import UploadSettings
from readytoship.ios.checks.usage_descriptions import UsageDescriptions
from readytoship.ios.checks.xcode_sdk import XcodeSdk

CHECKS = (
    XcodeSdk(),
    UploadSettings(),
    AppIcon(),
    IpadOrientations(),
    UsageDescriptions(),
    PrivacyManifest(),
    PrivacyReasons(),
    SdkManifests(),
    LiquidGlass(),
    IpadMultitasking(),
    UIWebViewUse(),
)

__all__ = [
    "CHECKS",
    "AppIcon",
    "IpadMultitasking",
    "IpadOrientations",
    "LiquidGlass",
    "PrivacyManifest",
    "PrivacyReasons",
    "SdkManifests",
    "UIWebViewUse",
    "UploadSettings",
    "UsageDescriptions",
    "XcodeSdk",
]
