import os
import tempfile
import unittest

from miniharness.core.session.deletion import SessionAlreadyOwnedError
from miniharness.core.session.persistence import JsonlPersistence


class SessionDeletionReservationTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = self._tmp.name
        self.persistence = JsonlPersistence(self.root, compression="none")
        self.session_id = "sess-delete"
        self.cwd = os.path.join(self._tmp.name, "work")
        os.makedirs(self.cwd, exist_ok=True)
        self.persistence.declare(self.session_id, {"cwd": self.cwd})

    def test_capabilities_and_reserve_delete(self):
        self.assertEqual(self.persistence.capabilities(), {"delete": True})
        with self.persistence.reserve_deletion(self.session_id, self.cwd) as reservation:
            path = self.persistence._paths[self.session_id]
            self.assertTrue(path.exists())
            reservation.delete()
        self.assertFalse(path.parent.exists())

    def test_second_reserve_conflicts(self):
        first = self.persistence.reserve_deletion(self.session_id, self.cwd)
        try:
            with self.assertRaises(SessionAlreadyOwnedError):
                self.persistence.reserve_deletion(self.session_id, self.cwd)
        finally:
            first.release()


if __name__ == "__main__":
    unittest.main()