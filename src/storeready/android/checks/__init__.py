"""Android checks: one module per store rule, each implementing core.Check[AndroidApp]."""

from storeready.android.checks.edge_to_edge import EdgeToEdge
from storeready.android.checks.large_screen import LargeScreen
from storeready.android.checks.page_size import PageSize
from storeready.android.checks.target_api import TargetApi

CHECKS = (TargetApi(), PageSize(), LargeScreen(), EdgeToEdge())

__all__ = ["CHECKS", "EdgeToEdge", "LargeScreen", "PageSize", "TargetApi"]
