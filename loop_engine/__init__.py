"""Minimal self-development loop engine."""

__version__ = "0.1.0"
from .improvement import (
    ContinuousImprovementCoordinator,
    ContinuousRunStore,
    CycleStore,
    ExplicitProductSignalsProvider,
    ProductDirectionProvider,
    PriorLoopOutcomesProvider,
    ProductSignalService,
    RepositoryStateProvider,
    TestHealthProvider,
    V3MissionExecutor,
)

__all__ = [
    "ContinuousImprovementCoordinator", "ContinuousRunStore", "CycleStore",
    "ExplicitProductSignalsProvider", "PriorLoopOutcomesProvider",
    "ProductDirectionProvider",
    "ProductSignalService", "RepositoryStateProvider", "TestHealthProvider",
    "V3MissionExecutor",
]
