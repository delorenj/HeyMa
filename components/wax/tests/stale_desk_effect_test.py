"""A desk effect run late is skipped, never run and never left failed.

Regression (HEYMA-53): clipboard-copy failed (`clipboard_unavailable`, no display on
2026-12-13; 30 s timeouts on 2026-11-13 backfills), exhausted, and held its items in
`enrichment_pending` with `passes.failed` red. A sweep "fix" would have pasted a
days-old transcript over whatever the operator had copied since.
"""
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

import yaml

from wax import frontmatter, ledger, passes

from gpu_busy_test import GpuBusyRunnerTest

STALE = 600


class StaleDeskEffectTest(GpuBusyRunnerTest):
    def setUp(self):
        super().setUp()
        self.registry = {"clipboard-copy": {"slug": "clipboard-copy", "enabled": True, "auto": True,
                                            "version": 1, "stale_after_s": STALE,
                                            "command": self.ok_command}}

    def published(self, ago_s):
        stamp = (datetime.now(timezone.utc) - timedelta(seconds=ago_s)).strftime("%Y-%m-%dT%H:%M:%S.000Z")
        ledger.connect().execute("UPDATE transcripts SET created_at=? WHERE item_id=?", (stamp, self.item))

    def clip_row(self):
        return ledger.connect().execute(
            "SELECT state, reason_code FROM passes WHERE item_id=? AND ep_slug='clipboard-copy'",
            (self.item,)).fetchone()

    # The parent's tests drive diarization; this class only runs its own.
    test_an_oom_is_recorded_as_gpu_busy_and_not_exhausted_at_three = None
    test_gpu_busy_still_dead_letters_at_its_own_bound = None
    test_a_real_failure_keeps_the_three_attempt_budget = None
    test_precheck_waits_without_loading_anything = None
    test_unknown_free_memory_runs_the_pass = None
    test_gpu_busy_notification_is_not_critical = None

    def test_fresh_transcript_runs_the_effect(self):
        self.published(30)
        self.assertEqual(passes.run(self.item, "clipboard-copy")["state"], "completed")
        self.assertTrue(self.ran.exists())

    def test_late_run_is_skipped_without_touching_the_desk(self):
        self.published(3 * 86400)
        result = passes.run(self.item, "clipboard-copy", attempt=4)
        self.assertEqual((result["state"], result["reason_code"]), ("skipped", "stale_desk_effect"))
        self.assertFalse(self.ran.exists(), "a late desk effect must not run")
        self.assertEqual(tuple(self.clip_row()), ("skipped", "stale_desk_effect"))
        note = frontmatter.read(self.md)[0]["wax"]["passes"]["clipboard-copy"]
        self.assertEqual(note["reason_code"], "stale_desk_effect")
        self.assertIn("min ago", note["detail"])
        self.assertEqual(ledger.failed_pass_rows(), [])

    def test_a_pass_without_the_field_is_never_stale(self):
        del self.registry["clipboard-copy"]["stale_after_s"]
        self.published(30 * 86400)
        self.assertEqual(passes.run(self.item, "clipboard-copy")["state"], "completed")

    def test_a_plan_frozen_before_the_field_still_honours_the_live_window(self):
        # The six HEYMA-53 items carry plans minted before stale_after_s existed.
        frozen = {k: v for k, v in self.registry["clipboard-copy"].items() if k != "stale_after_s"}
        self.published(5 * 86400)
        result = passes.run(self.item, "clipboard-copy", definition=frozen)
        self.assertEqual(result["reason_code"], "stale_desk_effect")
        self.assertFalse(self.ran.exists())

    def test_the_shipped_clipboard_pass_declares_it(self):
        shipped = Path(__file__).resolve().parents[1] / "config/passes.d/clipboard-copy.yaml"
        self.assertEqual(yaml.safe_load(shipped.read_text())["stale_after_s"], STALE)


del GpuBusyRunnerTest  # collected in its own module

if __name__ == "__main__":
    unittest.main()
