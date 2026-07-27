"""SQLite-backed, fail-closed replay reservations for publication dispatches."""

from __future__ import annotations

from contextlib import closing
from dataclasses import dataclass
from pathlib import Path
import re
import sqlite3
from typing import Protocol, runtime_checkable


_DISPATCH_ID_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{0,127}$")
_DIGEST_RE = re.compile(r"^[0-9a-f]{64}$")


@dataclass(frozen=True)
class ReplayReservation:
    status: str
    reason_code: str | None
    dispatch_id: str | None
    request_digest: str | None


@dataclass(frozen=True)
class ReplayRecord:
    dispatch_id: str
    request_digest: str
    state: str
    reserved_epoch: int
    expires_epoch: int
    result_digest: str | None
    terminal_epoch: int | None


@runtime_checkable
class ReplayStore(Protocol):
    """Durable reservation seam for local SQLite or a future HA backend."""

    def reserve(
        self,
        dispatch_id: object,
        request_digest: object,
        *,
        now_epoch: object,
        expires_epoch: object,
    ) -> ReplayReservation: ...

    def complete(
        self,
        dispatch_id: object,
        request_digest: object,
        result_digest: object,
        *,
        completed_epoch: object,
    ) -> ReplayRecord: ...

    def fail(
        self,
        dispatch_id: object,
        request_digest: object,
        failure_digest: object,
        *,
        failed_epoch: object,
    ) -> ReplayRecord: ...

    def read(self, dispatch_id: object) -> ReplayRecord | None: ...


class SqliteReplayStore:
    """Store only request identities and digests; raw payloads never enter SQLite."""

    def __init__(self, path: str | Path, *, timeout_seconds: float = 5.0) -> None:
        if not isinstance(timeout_seconds, (int, float)) or not 0 < timeout_seconds <= 30:
            raise ValueError("invalid timeout")
        self._path = str(path)
        if not self._path or self._path == ":memory:":
            raise ValueError("replay store requires a durable path")
        self._timeout_seconds = float(timeout_seconds)
        parent = Path(self._path).parent
        parent.mkdir(parents=True, exist_ok=True)
        with closing(self._connect()) as connection:
            with connection:
                connection.execute(
                    """
                    CREATE TABLE IF NOT EXISTS replay_reservations (
                        dispatch_id TEXT PRIMARY KEY,
                        request_digest TEXT NOT NULL,
                        state TEXT NOT NULL CHECK (state IN ('pending', 'completed', 'failed')),
                        reserved_epoch INTEGER NOT NULL,
                        expires_epoch INTEGER NOT NULL,
                        result_digest TEXT,
                        terminal_epoch INTEGER
                    )
                    """
                )

    def reserve(
        self,
        dispatch_id: object,
        request_digest: object,
        *,
        now_epoch: object,
        expires_epoch: object,
    ) -> ReplayReservation:
        dispatch = _dispatch_id(dispatch_id)
        digest = _digest(request_digest)
        now = _epoch(now_epoch)
        expires = _epoch(expires_epoch)
        if expires <= now:
            return ReplayReservation("abstain", "REQUEST_EXPIRED", None, None)
        connection = self._connect()
        try:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute(
                "SELECT request_digest FROM replay_reservations WHERE dispatch_id = ?",
                (dispatch,),
            ).fetchone()
            if row is not None:
                connection.execute("ROLLBACK")
                reason = "DISPATCH_REPLAY" if row[0] == digest else "DISPATCH_ID_COLLISION"
                return ReplayReservation("abstain", reason, None, None)
            connection.execute(
                """
                INSERT INTO replay_reservations (
                    dispatch_id, request_digest, state, reserved_epoch, expires_epoch
                ) VALUES (?, ?, 'pending', ?, ?)
                """,
                (dispatch, digest, now, expires),
            )
            connection.execute("COMMIT")
            return ReplayReservation("reserved", None, dispatch, digest)
        except Exception:
            _rollback(connection)
            raise
        finally:
            connection.close()

    def complete(
        self,
        dispatch_id: object,
        request_digest: object,
        result_digest: object,
        *,
        completed_epoch: object,
    ) -> ReplayRecord:
        return self._terminal_transition(
            dispatch_id,
            request_digest,
            result_digest,
            terminal_epoch=completed_epoch,
            target_state="completed",
        )

    def fail(
        self,
        dispatch_id: object,
        request_digest: object,
        failure_digest: object,
        *,
        failed_epoch: object,
    ) -> ReplayRecord:
        return self._terminal_transition(
            dispatch_id,
            request_digest,
            failure_digest,
            terminal_epoch=failed_epoch,
            target_state="failed",
        )

    def read(self, dispatch_id: object) -> ReplayRecord | None:
        dispatch = _dispatch_id(dispatch_id)
        with closing(self._connect()) as connection:
            row = connection.execute(
                """
                SELECT dispatch_id, request_digest, state, reserved_epoch,
                       expires_epoch, result_digest, terminal_epoch
                FROM replay_reservations WHERE dispatch_id = ?
                """,
                (dispatch,),
            ).fetchone()
        return _record(row) if row is not None else None

    def _terminal_transition(
        self,
        dispatch_id: object,
        request_digest: object,
        result_digest: object,
        *,
        terminal_epoch: object,
        target_state: str,
    ) -> ReplayRecord:
        dispatch = _dispatch_id(dispatch_id)
        request = _digest(request_digest)
        result = _digest(result_digest)
        terminal = _epoch(terminal_epoch)
        connection = self._connect()
        try:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute(
                """
                SELECT dispatch_id, request_digest, state, reserved_epoch,
                       expires_epoch, result_digest, terminal_epoch
                FROM replay_reservations WHERE dispatch_id = ?
                """,
                (dispatch,),
            ).fetchone()
            if row is None or row[1] != request:
                raise ValueError("replay reservation mismatch")
            if row[2] != "pending":
                if row[2] == target_state and row[5] == result:
                    connection.execute("COMMIT")
                    return _record(row)
                raise ValueError("replay reservation is terminal")
            connection.execute(
                """
                UPDATE replay_reservations
                SET state = ?, result_digest = ?, terminal_epoch = ?
                WHERE dispatch_id = ? AND state = 'pending'
                """,
                (target_state, result, terminal, dispatch),
            )
            updated = connection.execute(
                """
                SELECT dispatch_id, request_digest, state, reserved_epoch,
                       expires_epoch, result_digest, terminal_epoch
                FROM replay_reservations WHERE dispatch_id = ?
                """,
                (dispatch,),
            ).fetchone()
            connection.execute("COMMIT")
            assert updated is not None
            return _record(updated)
        except Exception:
            _rollback(connection)
            raise
        finally:
            connection.close()

    def _connect(self) -> sqlite3.Connection:
        return sqlite3.connect(self._path, timeout=self._timeout_seconds)


def _record(row: tuple[object, ...]) -> ReplayRecord:
    return ReplayRecord(
        dispatch_id=str(row[0]),
        request_digest=str(row[1]),
        state=str(row[2]),
        reserved_epoch=int(row[3]),
        expires_epoch=int(row[4]),
        result_digest=None if row[5] is None else str(row[5]),
        terminal_epoch=None if row[6] is None else int(row[6]),
    )


def _rollback(connection: sqlite3.Connection) -> None:
    try:
        connection.execute("ROLLBACK")
    except sqlite3.Error:
        pass


def _dispatch_id(value: object) -> str:
    if not isinstance(value, str) or _DISPATCH_ID_RE.fullmatch(value) is None:
        raise ValueError("invalid dispatch id")
    return value


def _digest(value: object) -> str:
    if not isinstance(value, str) or _DIGEST_RE.fullmatch(value) is None:
        raise ValueError("invalid digest")
    return value


def _epoch(value: object) -> int:
    if type(value) is not int or value < 0:
        raise ValueError("invalid epoch")
    return value


__all__ = ["ReplayRecord", "ReplayReservation", "ReplayStore", "SqliteReplayStore"]
