from .matcher import (
    CandidateEvaluation,
    InMemoryWatchMatchRepository,
    ProjectWatch,
    ProjectWatchMatcher,
    WatchMatch,
    WatchMatchAction,
    WatchMatchResult,
    WatchMatchStatus,
    WatchType,
)
from .repository import (
    SqliteWatchMatchRepository,
    SqliteWatchRepository,
    migrate_watches,
)

__all__ = [
    "CandidateEvaluation",
    "InMemoryWatchMatchRepository",
    "ProjectWatch",
    "ProjectWatchMatcher",
    "WatchMatch",
    "WatchMatchAction",
    "WatchMatchResult",
    "WatchMatchStatus",
    "WatchType",
    # persistence
    "SqliteWatchMatchRepository",
    "SqliteWatchRepository",
    "migrate_watches",
]
