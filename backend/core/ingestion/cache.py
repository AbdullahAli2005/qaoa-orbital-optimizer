"""Immutable, dated snapshot store (D-02).

Layout::

    <root>/<source>/<YYYY-MM-DD>/<group>/
        manifest.json      # provenance: request, fetched_at, per-file SHA-256, counts
        <data files>       # e.g. gp.tle, gp.json, vectors.csv, raw.txt

Snapshot ids are ``snap_<date>_<source>_<group>`` and map directly to a directory, so
experiments can pin an id and get byte-identical inputs forever. A snapshot is written to
a temporary directory and atomically renamed into place; existing snapshots are never
overwritten.
"""

from __future__ import annotations

import os
import re
import shutil
import tempfile
from collections.abc import Mapping
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field

from core.ingestion.errors import (
    SnapshotError,
    SnapshotExistsError,
    SnapshotIntegrityError,
    SnapshotNotFoundError,
)
from core.utils.hashing import file_sha256

MANIFEST_NAME = "manifest.json"
SCHEMA_VERSION = 1

SnapshotFormat = Literal["tle", "omm_json", "horizons_vectors", "donki_json", "json"]

_SOURCE_RE = re.compile(r"^[a-z][a-z0-9]*$")
_GROUP_RE = re.compile(r"^[a-z0-9][a-z0-9.\-]*$")
_FILE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._\-]*$")


def slugify(value: str) -> str:
    """Lower-case slug safe for group names: ``'Cosmos 1408 Debris'`` → ``'cosmos-1408-debris'``."""
    slug = re.sub(r"[^a-z0-9.]+", "-", value.lower()).strip("-.")
    if not slug:
        raise SnapshotError(f"cannot build a slug from {value!r}")
    return slug


def make_snapshot_id(source: str, group: str, snapshot_date: date) -> str:
    return f"snap_{snapshot_date.isoformat()}_{source}_{group}"


def parse_snapshot_id(snapshot_id: str) -> tuple[str, str, date]:
    """Inverse of :func:`make_snapshot_id` → ``(source, group, date)``."""
    parts = snapshot_id.split("_", 3)
    if len(parts) != 4 or parts[0] != "snap":
        raise SnapshotNotFoundError(f"malformed snapshot id: {snapshot_id!r}")
    _, date_str, source, group = parts
    try:
        snap_date = date.fromisoformat(date_str)
    except ValueError as exc:
        raise SnapshotNotFoundError(f"malformed snapshot id: {snapshot_id!r}") from exc
    if not _SOURCE_RE.match(source) or not _GROUP_RE.match(group):
        raise SnapshotNotFoundError(f"malformed snapshot id: {snapshot_id!r}")
    return source, group, snap_date


class FileEntry(BaseModel):
    name: str
    sha256: str
    bytes: int


class RequestInfo(BaseModel):
    """What was asked of the provider (secrets must never be stored here)."""

    url: str
    params: dict[str, Any] = Field(default_factory=dict)


class Manifest(BaseModel):
    schema_version: int = SCHEMA_VERSION
    id: str
    source: str
    group: str
    date: date
    fetched_at: datetime
    format: SnapshotFormat
    request: RequestInfo
    files: list[FileEntry]
    primary_file: str
    n_objects: int | None = None
    extras: dict[str, Any] = Field(default_factory=dict)

    def age_hours(self, now: datetime | None = None) -> float:
        now = now or datetime.now(UTC)
        return (now - self.fetched_at).total_seconds() / 3600.0

    def file(self, name: str) -> FileEntry:
        for entry in self.files:
            if entry.name == name:
                return entry
        raise SnapshotNotFoundError(f"snapshot {self.id} has no file {name!r}")


class SnapshotStore:
    """Filesystem-backed snapshot store rooted at ``root`` (e.g. ``data/snapshots``)."""

    def __init__(self, root: str | Path):
        self.root = Path(root)

    # ------------------------------------------------------------------ paths

    def path(self, snapshot_id: str) -> Path:
        source, group, snap_date = parse_snapshot_id(snapshot_id)
        return self.root / source / snap_date.isoformat() / group

    def exists(self, snapshot_id: str) -> bool:
        try:
            return (self.path(snapshot_id) / MANIFEST_NAME).is_file()
        except SnapshotNotFoundError:
            return False

    # ------------------------------------------------------------------ write

    def save(
        self,
        source: str,
        group: str,
        files: Mapping[str, bytes],
        *,
        fmt: SnapshotFormat,
        request: RequestInfo,
        primary_file: str | None = None,
        n_objects: int | None = None,
        extras: Mapping[str, Any] | None = None,
        snapshot_date: date | None = None,
        fetched_at: datetime | None = None,
        exist_ok: bool = False,
    ) -> Manifest:
        """Write a new snapshot atomically and return its manifest.

        If the snapshot already exists: returns the existing manifest when ``exist_ok``,
        otherwise raises :class:`SnapshotExistsError`. Existing data is never modified.
        """
        if not _SOURCE_RE.match(source):
            raise SnapshotError(f"invalid source name {source!r} (lowercase alnum only)")
        if not _GROUP_RE.match(group):
            raise SnapshotError(f"invalid group name {group!r}; use slugify()")
        if not files:
            raise SnapshotError("a snapshot needs at least one data file")
        for name in files:
            if not _FILE_RE.match(name) or name == MANIFEST_NAME:
                raise SnapshotError(f"invalid snapshot file name {name!r}")
        primary = primary_file or next(iter(files))
        if primary not in files:
            raise SnapshotError(f"primary file {primary!r} is not among the files")

        fetched_at = fetched_at or datetime.now(UTC)
        snap_date = snapshot_date or fetched_at.astimezone(UTC).date()
        snapshot_id = make_snapshot_id(source, group, snap_date)
        final_dir = self.path(snapshot_id)
        if (final_dir / MANIFEST_NAME).is_file():
            if exist_ok:
                return self.get(snapshot_id)
            raise SnapshotExistsError(f"snapshot {snapshot_id} already exists")

        final_dir.parent.mkdir(parents=True, exist_ok=True)
        tmp_dir = Path(tempfile.mkdtemp(prefix=f".{group}.", dir=final_dir.parent))
        try:
            entries = []
            for name, content in files.items():
                file_path = tmp_dir / name
                file_path.write_bytes(content)
                entries.append(
                    FileEntry(name=name, sha256=file_sha256(file_path), bytes=len(content))
                )
            manifest = Manifest(
                id=snapshot_id,
                source=source,
                group=group,
                date=snap_date,
                fetched_at=fetched_at,
                format=fmt,
                request=request,
                files=entries,
                primary_file=primary,
                n_objects=n_objects,
                extras=dict(extras or {}),
            )
            (tmp_dir / MANIFEST_NAME).write_text(
                manifest.model_dump_json(indent=2) + "\n", encoding="utf-8"
            )
            try:
                os.replace(tmp_dir, final_dir)
            except OSError:
                # Lost a race with a concurrent writer (or a stale empty dir exists).
                if (final_dir / MANIFEST_NAME).is_file():
                    if exist_ok:
                        return self.get(snapshot_id)
                    raise SnapshotExistsError(f"snapshot {snapshot_id} already exists") from None
                raise
        finally:
            shutil.rmtree(tmp_dir, ignore_errors=True)
        return manifest

    # ------------------------------------------------------------------ read

    def get(self, snapshot_id: str) -> Manifest:
        manifest_path = self.path(snapshot_id) / MANIFEST_NAME
        if not manifest_path.is_file():
            raise SnapshotNotFoundError(f"snapshot {snapshot_id} not found under {self.root}")
        return Manifest.model_validate_json(manifest_path.read_text(encoding="utf-8"))

    def read_file(self, snapshot_id: str, name: str | None = None, *, verify: bool = True) -> bytes:
        """Read a snapshot file (the primary one by default), checking its SHA-256."""
        manifest = self.get(snapshot_id)
        entry = manifest.file(name or manifest.primary_file)
        file_path = self.path(snapshot_id) / entry.name
        if not file_path.is_file():
            raise SnapshotIntegrityError(f"{snapshot_id}: file {entry.name} is missing")
        if verify and file_sha256(file_path) != entry.sha256:
            raise SnapshotIntegrityError(f"{snapshot_id}: {entry.name} does not match its SHA-256")
        return file_path.read_bytes()

    def verify(self, snapshot_id: str) -> list[str]:
        """Return a list of integrity problems (empty means the snapshot is intact)."""
        manifest = self.get(snapshot_id)
        base = self.path(snapshot_id)
        problems = []
        for entry in manifest.files:
            file_path = base / entry.name
            if not file_path.is_file():
                problems.append(f"{entry.name}: missing")
            elif file_sha256(file_path) != entry.sha256:
                problems.append(f"{entry.name}: SHA-256 mismatch")
        return problems

    def list(self, source: str | None = None, group: str | None = None) -> list[Manifest]:
        """All snapshots, newest first, optionally filtered by source and group."""
        if not self.root.is_dir():
            return []
        pattern = f"{source or '*'}/*/{group or '*'}/{MANIFEST_NAME}"
        manifests = []
        for manifest_path in self.root.glob(pattern):
            try:
                manifests.append(
                    Manifest.model_validate_json(manifest_path.read_text(encoding="utf-8"))
                )
            except ValueError:
                continue  # corrupt manifest: surfaced by verify(), not by listing
        return sorted(manifests, key=lambda m: (m.date, m.fetched_at), reverse=True)

    def latest(self, source: str, group: str) -> Manifest | None:
        snapshots = self.list(source, group)
        return snapshots[0] if snapshots else None
