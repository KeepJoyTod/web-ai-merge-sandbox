from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
import inspect
import unittest

from ai_merge_platform.github.replay import ReplayStore, SqliteReplayStore


DISPATCH_ID = "dispatch-20260725-0001"
REQUEST_DIGEST = "a" * 64
RESULT_DIGEST = "b" * 64


class SqliteReplayStoreTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "replay.sqlite3"
        self.store = SqliteReplayStore(self.path)

    def test_first_request_reserves_and_duplicate_is_rejected(self) -> None:
        first = self.store.reserve(DISPATCH_ID, REQUEST_DIGEST, now_epoch=100, expires_epoch=200)
        second = self.store.reserve(DISPATCH_ID, REQUEST_DIGEST, now_epoch=101, expires_epoch=200)

        self.assertEqual("reserved", first.status)
        self.assertEqual("abstain", second.status)
        self.assertEqual("DISPATCH_REPLAY", second.reason_code)

    def test_dispatch_collision_and_expired_request_fail_closed(self) -> None:
        self.store.reserve(DISPATCH_ID, REQUEST_DIGEST, now_epoch=100, expires_epoch=200)
        collision = self.store.reserve(DISPATCH_ID, "c" * 64, now_epoch=101, expires_epoch=200)
        expired = self.store.reserve("dispatch-expired", REQUEST_DIGEST, now_epoch=200, expires_epoch=200)

        self.assertEqual("DISPATCH_ID_COLLISION", collision.reason_code)
        self.assertEqual("REQUEST_EXPIRED", expired.reason_code)

    def test_completion_is_exact_and_terminal(self) -> None:
        self.store.reserve(DISPATCH_ID, REQUEST_DIGEST, now_epoch=100, expires_epoch=200)
        completed = self.store.complete(
            DISPATCH_ID,
            REQUEST_DIGEST,
            RESULT_DIGEST,
            completed_epoch=120,
        )

        self.assertEqual("completed", completed.state)
        self.assertEqual(RESULT_DIGEST, completed.result_digest)
        with self.assertRaises(ValueError):
            self.store.complete(DISPATCH_ID, "c" * 64, RESULT_DIGEST, completed_epoch=121)
        replay = self.store.reserve(DISPATCH_ID, REQUEST_DIGEST, now_epoch=122, expires_epoch=200)
        self.assertEqual("DISPATCH_REPLAY", replay.reason_code)

    def test_concurrent_reservation_has_exactly_one_winner(self) -> None:
        def reserve_once(_: int) -> str:
            store = SqliteReplayStore(self.path)
            return store.reserve(
                DISPATCH_ID,
                REQUEST_DIGEST,
                now_epoch=100,
                expires_epoch=200,
            ).status

        with ThreadPoolExecutor(max_workers=8) as executor:
            statuses = list(executor.map(reserve_once, range(8)))

        self.assertEqual(1, statuses.count("reserved"))
        self.assertEqual(7, statuses.count("abstain"))

    def test_public_schema_stores_no_payload_or_credentials(self) -> None:
        prohibited = {"payload", "token", "secret", "patch", "prompt"}
        for method in (self.store.reserve, self.store.complete, self.store.fail):
            self.assertFalse(prohibited & set(inspect.signature(method).parameters))

    def test_sqlite_store_implements_the_public_replay_store_protocol(self) -> None:
        self.assertIsInstance(self.store, ReplayStore)


if __name__ == "__main__":
    unittest.main()
