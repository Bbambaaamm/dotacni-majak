from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from typing import Callable

from dotacni_majak_search import MatchBand
from dotacni_majak_watches.matcher import (
    ProjectWatch,
    WatchMatch,
    WatchMatchStatus,
)


def _now(clock: Callable[[], datetime] | None = None) -> datetime:
    if clock is not None:
        return clock()
    return datetime.now(timezone.utc)


def _format_ts(ts: datetime) -> str:
    return ts.strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def _encode_reason_codes(codes: tuple[str, ...]) -> str:
    return json.dumps(list(codes))


def _decode_reason_codes(raw: str) -> tuple[str, ...]:
    return tuple(json.loads(raw))


# ---------------------------------------------------------------------------
# SqliteWatchMatchRepository — persistence for watch_matches
# ---------------------------------------------------------------------------

class SqliteWatchMatchRepository:
    """Persist :class:`WatchMatch` records to the ``watch_matches`` table.

    Mirrors the :class:`InMemoryWatchMatchRepository` interface so it can be
    dropped into :class:`ProjectWatchMatcher` without changing the matcher.
    """

    def __init__(
        self,
        connection: sqlite3.Connection,
        *,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._conn = connection
        self._clock = clock

    def latest(
        self, watch_id: str, grant_call_id: str
    ) -> WatchMatch | None:
        row = self._conn.execute(
            """SELECT id, watch_id, project_id, grant_call_id,
                      grant_call_version_id, status, match_band,
                      relevance_score_ppm, reason_codes_json,
                      notification_candidate, dedupe_key, created_at, updated_at
               FROM watch_matches
               WHERE watch_id = ? AND grant_call_id = ?
               ORDER BY updated_at DESC, id DESC
               LIMIT 1""",
            (watch_id, grant_call_id),
        ).fetchone()
        if row is None:
            return None
        return self._row_to_match(row)

    def save(self, match: WatchMatch) -> None:
        existing = self._conn.execute(
            "SELECT 1 FROM watch_matches WHERE dedupe_key = ?",
            (match.dedupe_key,),
        ).fetchone()
        now = _now(self._clock)
        ts = _format_ts(now)
        if existing is not None:
            self._conn.execute(
                """UPDATE watch_matches SET
                    watch_id = ?, project_id = ?, grant_call_id = ?,
                    grant_call_version_id = ?, status = ?, match_band = ?,
                    relevance_score_ppm = ?, reason_codes_json = ?,
                    notification_candidate = ?, updated_at = ?
                    WHERE dedupe_key = ?""",
                (
                    match.watch_id,
                    match.project_id,
                    match.grant_call_id,
                    match.grant_call_version_id,
                    match.status.value,
                    match.match_band.value,
                    int(match.relevance_score * 1_000_000),
                    _encode_reason_codes(match.reason_codes),
                    1 if match.notification_candidate else 0,
                    ts,
                    match.dedupe_key,
                ),
            )
        else:
            self._conn.execute(
                """INSERT INTO watch_matches (
                    id, watch_id, project_id, grant_call_id,
                    grant_call_version_id, status, match_band,
                    relevance_score_ppm, reason_codes_json,
                    notification_candidate, dedupe_key, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    match.id,
                    match.watch_id,
                    match.project_id,
                    match.grant_call_id,
                    match.grant_call_version_id,
                    match.status.value,
                    match.match_band.value,
                    int(match.relevance_score * 1_000_000),
                    _encode_reason_codes(match.reason_codes),
                    1 if match.notification_candidate else 0,
                    match.dedupe_key,
                    ts,
                    ts,
                ),
            )
        self._conn.commit()

    @classmethod
    def _row_to_match(cls, row: tuple) -> WatchMatch:
        return WatchMatch(
            id=row[0],
            watch_id=row[1],
            project_id=row[2],
            grant_call_id=row[3],
            grant_call_version_id=row[4],
            status=WatchMatchStatus(row[5]),
            match_band=MatchBand(row[6]),
            relevance_score=row[7] / 1_000_000,
            reason_codes=_decode_reason_codes(row[8]),
            notification_candidate=bool(row[9]),
            dedupe_key=row[10],
        )


# ---------------------------------------------------------------------------
# SqliteWatchRepository — CRUD for watches
# ---------------------------------------------------------------------------

class SqliteWatchRepository:
    """Persist and query :class:`ProjectWatch` records in the ``watches`` table.

    Supports the fields required for project watches: id, project_id,
    minimum_match_band, enabled.  ``user_id`` and ``filter_json`` are
    accepted for ownership tracking and filter snapshots but are not surfaced
    in the :class:`ProjectWatch` domain object in this slice.
    """

    def __init__(
        self,
        connection: sqlite3.Connection,
        *,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._conn = connection
        self._clock = clock

    def save_project_watch(
        self,
        watch: ProjectWatch,
        *,
        user_id: str | None = None,
        filter_json: str | None = None,
    ) -> None:
        """Persist or update a ProjectWatch. Idempotent by ``id``."""
        now = _now(self._clock)
        self._conn.execute(
            """INSERT INTO watches (
                id, user_id, watch_type, project_id, grant_call_id,
                ontology_term_id, provider_id, geography_id,
                filter_json, minimum_match_band, enabled,
                created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                enabled = excluded.enabled,
                minimum_match_band = excluded.minimum_match_band,
                filter_json = excluded.filter_json,
                updated_at = excluded.updated_at""",
            (
                watch.id,
                user_id,
                "PROJECT",
                watch.project_id,
                None,
                None,
                None,
                None,
                filter_json,
                watch.minimum_match_band.value,
                1 if watch.enabled else 0,
                _format_ts(now),
                _format_ts(now),
            ),
        )
        self._conn.commit()

    def get_project_watch(self, watch_id: str) -> ProjectWatch | None:
        row = self._conn.execute(
            """SELECT id, project_id, minimum_match_band, enabled
               FROM watches
               WHERE id = ? AND watch_type = 'PROJECT'""",
            (watch_id,),
        ).fetchone()
        if row is None:
            return None
        return ProjectWatch(
            id=row[0],
            project_id=row[1],
            minimum_match_band=MatchBand(row[2]),
            enabled=bool(row[3]),
        )

    def list_project_watches(self) -> list[ProjectWatch]:
        rows = self._conn.execute(
            """SELECT id, project_id, minimum_match_band, enabled
               FROM watches
               WHERE watch_type = 'PROJECT' AND enabled = 1
               ORDER BY id""",
        ).fetchall()
        return [
            ProjectWatch(
                id=r[0],
                project_id=r[1],
                minimum_match_band=MatchBand(r[2]),
                enabled=bool(r[3]),
            )
            for r in rows
        ]

    def set_enabled(self, watch_id: str, enabled: bool) -> None:
        self._conn.execute(
            """UPDATE watches SET enabled = ?, updated_at = ?
               WHERE id = ?""",
            (1 if enabled else 0, _format_ts(_now(self._clock)), watch_id),
        )
        self._conn.commit()

    def delete(self, watch_id: str) -> None:
        self._conn.execute("DELETE FROM watches WHERE id = ?", (watch_id,))
        self._conn.commit()

    def get_by_user_id(self, user_id: str) -> list[ProjectWatch]:
        rows = self._conn.execute(
            """SELECT id, project_id, minimum_match_band, enabled
               FROM watches
               WHERE user_id = ? AND watch_type = 'PROJECT'
               ORDER BY id""",
            (user_id,),
        ).fetchall()
        return [
            ProjectWatch(
                id=r[0],
                project_id=r[1],
                minimum_match_band=MatchBand(r[2]),
                enabled=bool(r[3]),
            )
            for r in rows
        ]


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------

def migrate_watches(connection: sqlite3.Connection) -> None:
    """Apply watch-related migrations to an existing connection.

    Call this after the core migrations have been applied, or pass a
    connection that has already been fully migrated.
    """
    connection.execute("PRAGMA foreign_keys = ON")