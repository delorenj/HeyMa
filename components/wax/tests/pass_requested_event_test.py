import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from wax import events, ledger, paths


def _close_test_connection() -> None:
    connection = getattr(ledger._local, "conn", None)
    if connection is not None:
        connection.close()
        del ledger._local.conn


class PassRequestedEventTest(unittest.TestCase):
    def test_a_pass_run_is_one_event_and_no_command(self):
        """Wax runs its own passes, so a command would only expire unread on the bus (BB-49)."""
        with tempfile.TemporaryDirectory() as directory, \
                patch.object(paths, "DB", Path(directory) / "wax.db"), patch.object(paths, "VAR", Path(directory)):
            _close_test_connection()
            try:
                cid = events.emit_ep_requested("item-1", "title-slug", ["/bin/true"], 2)
                rows = ledger.connect().execute("SELECT subject, envelope FROM outbox ORDER BY id").fetchall()
            finally:
                _close_test_connection()
        self.assertEqual([r["subject"] for r in rows], ["bloodbank.evt.audio.task.requested"])
        envelope = json.loads(rows[0]["envelope"])
        self.assertEqual(cid, events.command_id_for("item-1", "title-slug", 2))
        self.assertEqual((envelope["correlationid"], envelope["causationid"], envelope["data"]["command_id"]), (cid, cid, cid))
        self.assertEqual(envelope["data"]["argv"], ["/bin/true"])
        self.assertNotIn("command_subject", envelope["data"])


if __name__ == "__main__":
    unittest.main()
