"""Exception hierarchy for data ingestion."""

from __future__ import annotations


class IngestionError(Exception):
    """Base class for every ingestion failure."""


class FetchError(IngestionError):
    """A remote request failed (after retries) or returned an unusable payload."""

    def __init__(self, message: str, *, url: str | None = None, status: int | None = None):
        super().__init__(message)
        self.url = url
        self.status = status


class RateLimitedError(FetchError):
    """The provider refused the request because of its rate/frequency policy."""


class NotConfiguredError(IngestionError):
    """A source needs credentials or settings that are not configured."""


class TLEParseError(IngestionError):
    """A TLE/OMM record failed validation."""


class SnapshotError(IngestionError):
    """Base class for snapshot-store problems."""


class SnapshotNotFoundError(SnapshotError):
    pass


class SnapshotExistsError(SnapshotError):
    pass


class SnapshotIntegrityError(SnapshotError):
    """A snapshot file no longer matches the SHA-256 recorded in its manifest."""
