"""Android checks: one module per store rule, each implementing core.Check[AndroidApp]."""

from readytoship.android.checks.dex_optimization import DexOptimization
from readytoship.android.checks.edge_to_edge import EdgeToEdge
from readytoship.android.checks.exported_components import ExportedComponents
from readytoship.android.checks.foreground_services import ForegroundServices
from readytoship.android.checks.large_screen import LargeScreen
from readytoship.android.checks.page_size import PageSize
from readytoship.android.checks.play_billing import PlayBilling
from readytoship.android.checks.play_permissions import PlayPermissions
from readytoship.android.checks.release_build import ReleaseBuild
from readytoship.android.checks.sign_in_restore import SignInRestore
from readytoship.android.checks.target_api import TargetApi
from readytoship.android.checks.wear_feature import WearFeature

CHECKS = (
    TargetApi(),
    PageSize(),
    LargeScreen(),
    EdgeToEdge(),
    ForegroundServices(),
    PlayPermissions(),
    ReleaseBuild(),
    ExportedComponents(),
    PlayBilling(),
    WearFeature(),
    DexOptimization(),
    SignInRestore(),
)

__all__ = [
    "CHECKS",
    "DexOptimization",
    "EdgeToEdge",
    "ExportedComponents",
    "ForegroundServices",
    "LargeScreen",
    "PageSize",
    "PlayBilling",
    "PlayPermissions",
    "ReleaseBuild",
    "SignInRestore",
    "TargetApi",
    "WearFeature",
]
