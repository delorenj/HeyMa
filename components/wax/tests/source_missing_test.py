"""HEYMA-54: a work item whose audio is provably gone is written off, loudly and reversibly.

2026-10-14: an `rm -rf inbox/` removed 212 never-backed-up recordings. The ledger rows stayed
`pending` for two months, because the DISK drives the queue (worker.next_item walks the inbox) and
every surface read disk presence, so a row with no file was invisible by construction.

`worker.sweep_missing_sources()` (owned by the waxd Worker, run inside its SWEEP_INTERVAL_S block)
writes the state `source_missing`. These tests pin its safety (ENOENT only, an existing root, two
sweeps plus a grace, never the claimed or fenced item, re-checked under the selection lock, nothing
deleted or moved), the way back (the same bytes under inbox/ revive the row; `wax skip` acknowledges
a loss) and that `reconcile --rebuild` does not resurrect the rows as `pending`.

The disk is real (a temp WAX_ROOT); only S3 is a `backups` row, as everywhere else in the suite.
"""

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from wax import documents, ledger, paths, reconcile, state, worker

GRACE = 900.0
T0 = 1_800_000_000.0   # an arbitrary "now": the sweep takes its clock as an argument


def _close_test_connection() -> None:
    connection = getattr(ledger._local, "conn", None)
    if connection is not None:
        connection.close()
        del ledger._local.conn


class Env(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="srcmissing-")
        self.addCleanup(self.tmp.cleanup)
        base = Path(os.path.realpath(self.tmp.name))
        self.root = base / "waxroot"
        self.home = base / "home"
        for d in ("inbox", "archive", "skipped", "var"):
            (self.root / d).mkdir(parents=True)
        self.home.mkdir()
        self.desktop = MagicMock()
        _close_test_connection()
        self.patches = [
            patch.object(paths, "HOME", self.home),
            patch.object(paths, "AUDIO", self.root), patch.object(paths, "INBOX", self.root / "inbox"),
            patch.object(paths, "ARCHIVE", self.root / "archive"),
            patch.object(paths, "SKIPPED", self.root / "skipped"),
            patch.object(paths, "VAR", self.root / "var"), patch.object(paths, "DB", self.root / "var/wax.db"),
            patch.object(state, "CLAIM_FILE", self.root / "var/inbox.claim"),
            patch.object(worker, "desktop", self.desktop),
        ]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in reversed(self.patches):
            p.stop()
        _close_test_connection()

    # -- fixtures
    def drop(self, name: str, *, state_: str = "pending", backed: bool = False, sub: str = "",
             body: bytes = b"") -> tuple[str, Path]:
        path = self.root / "inbox" / sub / name if sub else self.root / "inbox" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(body or (name.encode() * 6))
        item = ledger.upsert_item(path)
        if state_ != "pending":
            ledger.set_item_state(item, state_, cause="test")
        if backed:
            self.backup(item)
        return item, path

    def backup(self, item: str) -> None:
        ledger.connect().execute(
            "INSERT INTO backups(item_id,s3_key,bucket,bytes,verified_at) VALUES(?,?,?,?,?)",
            (item, f"k/{item}", "recordings", 1, "2026-01-01T00:00:00Z"))

    def state_of(self, item: str) -> str:
        return ledger.connect().execute("SELECT state FROM items WHERE item_id=?", (item,)).fetchone()["state"]

    def last(self, item: str) -> dict:
        return dict(ledger.connect().execute(
            "SELECT from_state,to_state,cause_code,evidence FROM transitions WHERE machine='item' AND subject=? "
            "ORDER BY seq DESC LIMIT 1", (item,)).fetchone())

    def sweep_twice(self, **kw) -> dict:
        """The first sweep sights it, the second (one grace later) confirms it."""
        worker.sweep_missing_sources(now=T0, grace_s=GRACE, **kw)
        return worker.sweep_missing_sources(now=T0 + GRACE, grace_s=GRACE, **kw)

    def pending_map(self) -> dict:
        return json.loads(ledger.meta_get(worker.META_SOURCE_MISSING_PENDING) or "{}")


class SweepTest(Env):
    def test_flips_after_two_sweeps_and_the_grace_and_not_before(self):
        item, path = self.drop("memo.ogg")
        path.unlink()
        first = worker.sweep_missing_sources(now=T0, grace_s=GRACE)
        self.assertEqual((first["absent"], first["pending"], first["marked"]), (1, 1, []))
        self.assertEqual(self.state_of(item), "pending", "one sweep of grace")
        early = worker.sweep_missing_sources(now=T0 + GRACE - 1, grace_s=GRACE)
        self.assertEqual(early["marked"], [], "seen twice but inside the grace")
        self.assertEqual(self.pending_map(), {item: T0}, "the first sighting is kept, not reset")
        out = worker.sweep_missing_sources(now=T0 + GRACE, grace_s=GRACE)
        self.assertEqual([m["item_id"] for m in out["marked"]], [item])
        self.assertEqual(self.state_of(item), "source_missing")
        row = self.last(item)
        self.assertEqual((row["from_state"], row["to_state"], row["cause_code"]),
                         ("pending", "source_missing", "source_missing"))
        for field in ("path=", "bytes=", "first_seen=", "verified_backup=no", "previous_state=pending"):
            self.assertIn(field, row["evidence"])
        self.assertEqual(self.pending_map(), {}, "a written-off row is no longer a sighting")

    def test_a_verified_backup_makes_it_restorable_not_lost(self):
        item, path = self.drop("kept.ogg", state_="archived", backed=True)
        path.unlink()
        out = self.sweep_twice()
        self.assertEqual(out["marked"][0]["cause_code"], "source_in_s3_only")
        self.assertEqual(self.last(item)["cause_code"], "source_in_s3_only")
        self.assertEqual(self.last(item)["from_state"], "archived")

    def test_every_work_state_is_covered_and_other_states_are_left_alone(self):
        ids = {}
        for state_ in ("pending", "archived", "transcribed", "complete", "skipped", "enrichment_pending"):
            ids[state_], path = self.drop(f"{state_}.ogg", state_=state_)
            path.unlink()
        # failed/suspect are covered only when no verified backup exists (see the test below)
        ids["failed"], path = self.drop("failed.ogg", state_="failed", backed=True)
        path.unlink()
        self.sweep_twice()
        for state_, item in ids.items():
            want = "source_missing" if state_ in worker.WORK_STATES else state_
            self.assertEqual(self.state_of(item), want, state_)

    def test_a_failed_or_suspect_row_with_no_verified_backup_is_a_loss_too(self):
        # archive_failed / s3_reverify_failed: the file on disk was the ONLY copy. An `rm -rf` of
        # inbox/ + recovered/ (2026-10-14) leaves exactly this behind, and "failed + gone" read as history.
        lost_failed, lf = self.drop("lostfailed.ogg", state_="failed")
        lost_suspect, ls = self.drop("lostsuspect.ogg", state_="suspect")
        safe_failed, sf = self.drop("safefailed.ogg", state_="failed", backed=True)
        for p in (lf, ls, sf):
            p.unlink()
        self.assertEqual({r["item_id"] for r in worker.vanished_work_items()}, {lost_failed, lost_suspect},
                         "doctor sees them before the sweep has run")
        out = self.sweep_twice()
        self.assertEqual({m["item_id"] for m in out["marked"]}, {lost_failed, lost_suspect})
        self.assertEqual(self.state_of(lost_failed), "source_missing")
        self.assertEqual(self.state_of(lost_suspect), "source_missing")
        self.assertEqual(self.state_of(safe_failed), "failed", "a backed-up failed row is history, as before")
        row = self.last(lost_failed)
        self.assertEqual((row["from_state"], row["cause_code"]), ("failed", "source_missing"))
        self.assertIn("previous_state=failed", row["evidence"])

    def test_a_failed_row_that_gains_a_backup_before_the_writeoff_is_left_alone(self):
        item, path = self.drop("late.ogg", state_="failed")
        path.unlink()
        self.assertIsNotNone(worker._write_off_missing_source(item, worker.source_roots(), dry_run=True))
        self.backup(item)
        self.assertIsNone(worker._write_off_missing_source(item, worker.source_roots(), dry_run=False),
                          "re-checked under the lock: backed-up failed rows are history")
        self.assertEqual(self.state_of(item), "failed")

    def test_a_row_whose_path_was_reused_by_another_recording_is_not_hidden(self):
        # `New Recording.m4a` again: the old bytes are gone, a different file sits at the same path.
        # The worker reaches only the newcomer (identify() resolves the path to its bytes), so the old
        # row was invisible: the recorded path exists, so "file_absent" said nothing.
        old, path = self.drop("New Recording.m4a", body=b"the first recording" * 3)
        path.write_bytes(b"a different recording" * 3)
        new = ledger.upsert_item(path)
        self.assertNotEqual(old, new)
        out = self.sweep_twice()
        self.assertEqual([m["item_id"] for m in out["marked"]], [old])
        self.assertEqual((self.state_of(old), self.state_of(new)), ("source_missing", "pending"))
        self.assertIn("path_reused=yes", self.last(old)["evidence"])
        self.assertTrue(path.exists(), "nothing is deleted or moved")

    def test_an_unhashed_newcomer_at_the_path_is_unknown_not_other(self):
        # No files_seen entry for the new bytes yet (reconcile has not run): never hash inside the sweep.
        item, path = self.drop("unhashed.ogg")
        path.write_bytes(b"swapped in after the last reconcile")
        os.utime(path, ns=(1, 1))
        with patch.object(ledger, "sha256_file", side_effect=AssertionError("the sweep must not hash")):
            out = self.sweep_twice()
        self.assertEqual((out["absent"], out["marked"]), (0, []))
        self.assertEqual(self.state_of(item), "pending")

    def test_the_items_own_file_is_never_taken_for_another_item(self):
        item, path = self.drop("mine.ogg")
        ledger.identify(path)
        self.assertFalse(ledger.path_holds_other_item(str(path), item))
        self.assertFalse(ledger.path_holds_other_item(str(self.root / "inbox" / "absent.ogg"), item))

    def test_present_files_are_never_flagged(self):
        item, _ = self.drop("here.ogg")
        out = self.sweep_twice()
        self.assertEqual((out["checked"], out["absent"], out["marked"]), (1, 0, []))
        self.assertEqual(self.state_of(item), "pending")

    def test_the_claimed_item_and_a_fenced_item_are_never_flagged(self):
        claimed, cpath = self.drop("claimed.ogg")
        fenced, fpath = self.drop("fenced.ogg")
        worker._write_claim(claimed, cpath, "archive")
        ledger.connect().execute("INSERT INTO item_fences(item_id,split_id,reason,created_at) "
                                 "VALUES(?,?,?,?)", (fenced, "split-1", "test", "2026-01-01T00:00:00Z"))
        cpath.unlink()
        fpath.unlink()
        out = self.sweep_twice()
        self.assertEqual((out["absent"], out["marked"]), (0, []))
        self.assertEqual((self.state_of(claimed), self.state_of(fenced)), ("pending", "pending"))

    def test_relative_outside_and_unstattable_paths_are_unknown_not_absent(self):
        rel, _ = self.drop("rel.ogg")
        out_, _ = self.drop("out.ogg")
        deny, dpath = self.drop("deny.ogg")
        conn = ledger.connect()
        conn.execute("UPDATE items SET path='inbox/rel.ogg' WHERE item_id=?", (rel,))
        conn.execute("UPDATE items SET path='/nonexistent-elsewhere/out.ogg' WHERE item_id=?", (out_,))
        for exc in (PermissionError(13, "denied"), OSError(5, "I/O error")):
            with self.subTest(exc=exc), patch.object(documents.os, "lstat", side_effect=exc):
                out = self.sweep_twice()
                self.assertEqual(out["marked"], [])
        out = self.sweep_twice()   # lstat works again: the relative and outside rows still cannot be judged
        self.assertEqual([m["item_id"] for m in out["marked"]], [])
        self.assertEqual({self.state_of(i) for i in (rel, out_, deny)}, {"pending"})
        self.assertTrue(dpath.exists())

    def test_a_missing_root_flags_nothing_and_keeps_the_sightings(self):
        item, path = self.drop("a.ogg")
        path.unlink()
        worker.sweep_missing_sources(now=T0, grace_s=GRACE)
        self.assertEqual(self.pending_map(), {item: T0})
        vanished = self.root.parent / "waxroot-away"
        self.root.rename(vanished)
        try:
            out = worker.sweep_missing_sources(now=T0 + 5 * GRACE, grace_s=GRACE, roots=[])
            self.assertEqual(out["marked"], [])
            # the real root is also gone now: source_roots() finds nothing to judge against
            self.assertEqual(worker.source_roots(), [])
            self.assertEqual(worker.sweep_missing_sources(now=T0 + 5 * GRACE, grace_s=GRACE)["marked"], [])
        finally:
            vanished.rename(self.root)
        self.assertEqual(self.state_of(item), "pending")

    def test_the_retired_audio_root_counts_when_it_exists(self):
        legacy = self.home / "audio" / "inbox"
        legacy.mkdir(parents=True)
        old = legacy / "july.mp3"
        old.write_bytes(b"july")
        item = ledger.upsert_item(old)
        self.assertIn(os.path.realpath(self.home / "audio"), worker.source_roots())
        old.unlink()
        self.sweep_twice()
        self.assertEqual(self.state_of(item), "source_missing")

    def test_a_blink_between_sweeps_resets_the_sighting(self):
        item, path = self.drop("blink.ogg")
        body = path.read_bytes()
        path.unlink()
        worker.sweep_missing_sources(now=T0, grace_s=GRACE)
        path.write_bytes(body)
        worker.sweep_missing_sources(now=T0 + GRACE, grace_s=GRACE)
        self.assertEqual(self.pending_map(), {})
        path.unlink()
        out = worker.sweep_missing_sources(now=T0 + 2 * GRACE, grace_s=GRACE)
        self.assertEqual(out["marked"], [], "never missing on two sweeps in a row")
        self.assertEqual(self.state_of(item), "pending")
        out = worker.sweep_missing_sources(now=T0 + 3 * GRACE, grace_s=GRACE)
        self.assertEqual(len(out["marked"]), 1)

    def test_it_is_idempotent(self):
        item, path = self.drop("once.ogg")
        path.unlink()
        self.sweep_twice()
        before = ledger.connect().execute("SELECT COUNT(*) AS n FROM transitions").fetchone()["n"]
        again = worker.sweep_missing_sources(now=T0 + 3 * GRACE, grace_s=GRACE)
        self.assertEqual((again["checked"], again["marked"]), (0, []))
        after = ledger.connect().execute("SELECT COUNT(*) AS n FROM transitions").fetchone()["n"]
        self.assertEqual(before, after)

    def test_a_dry_run_writes_nothing_not_even_the_sightings(self):
        item, path = self.drop("dry.ogg")
        path.unlink()
        worker.sweep_missing_sources(now=T0, grace_s=GRACE)
        out = worker.sweep_missing_sources(now=T0 + GRACE, grace_s=GRACE, dry_run=True)
        self.assertEqual([m["item_id"] for m in out["marked"]], [item], "reports what it would do")
        self.assertEqual(self.state_of(item), "pending")
        self.assertEqual(self.pending_map(), {item: T0})
        self.desktop.notify.assert_not_called()

    def test_nothing_is_deleted_or_moved(self):
        item, path = self.drop("kept.ogg")
        other = self.drop("other.ogg")[1]
        skipped = self.root / "skipped" / "s.ogg"
        skipped.write_bytes(b"parked")
        path.unlink()
        before = sorted(p.relative_to(self.root).as_posix() for p in self.root.rglob("*") if p.is_file()
                        and p.name != "wax.db" and not p.name.startswith("wax.db-"))
        self.sweep_twice()
        after = sorted(p.relative_to(self.root).as_posix() for p in self.root.rglob("*") if p.is_file()
                       and p.name != "wax.db" and not p.name.startswith("wax.db-"))
        self.assertEqual(before, after)
        self.assertTrue(other.exists() and skipped.exists())

    def test_one_batch_notification_per_sweep_not_one_per_item(self):
        for n in range(3):
            self.drop(f"gone{n}.ogg")[1].unlink()
        kept, kpath = self.drop("kept.ogg", state_="archived", backed=True)
        kpath.unlink()
        out = self.sweep_twice()
        self.assertEqual(len(out["marked"]), 4)
        self.assertEqual(self.desktop.notify.call_count, 1)
        title, body = self.desktop.notify.call_args.args
        self.assertIn("4 recording(s) vanished from disk", title)
        self.assertIn("3 with NO verified S3 copy", body)
        self.assertIn("1 restorable from S3", body)
        self.assertEqual(self.desktop.notify.call_args.kwargs["urgency"], "critical")
        worker.sweep_missing_sources(now=T0 + 3 * GRACE, grace_s=GRACE)
        self.assertEqual(self.desktop.notify.call_count, 1, "a sweep that wrote nothing is silent")

    def test_a_restorable_only_loss_is_not_critical(self):
        _, path = self.drop("kept.ogg", state_="archived", backed=True)
        path.unlink()
        self.sweep_twice()
        self.assertEqual(self.desktop.notify.call_args.kwargs["urgency"], "normal")

    def test_the_writeoff_rechecks_everything_under_the_selection_lock(self):
        item, path = self.drop("late.ogg")
        # present now: a stale snapshot must not write it off
        self.assertIsNone(worker._write_off_missing_source(item, worker.source_roots(), dry_run=False))
        path.unlink()
        worker._write_claim(item, path, "claimed")
        self.assertIsNone(worker._write_off_missing_source(item, worker.source_roots(), dry_run=False), "claimed")
        worker._clear_claim()
        ledger.connect().execute("UPDATE items SET state='complete' WHERE item_id=?", (item,))
        self.assertIsNone(worker._write_off_missing_source(item, worker.source_roots(), dry_run=False), "moved on")
        ledger.connect().execute("UPDATE items SET state='pending' WHERE item_id=?", (item,))
        self.assertIsNotNone(worker._write_off_missing_source(item, worker.source_roots(), dry_run=False))
        self.assertEqual(self.state_of(item), "source_missing")

    def test_vanished_work_items_is_the_unswept_view_doctor_reads(self):
        item, path = self.drop("v.ogg")
        self.assertEqual(worker.vanished_work_items(), [])
        path.unlink()
        self.assertEqual([r["item_id"] for r in worker.vanished_work_items()], [item])
        self.sweep_twice()
        self.assertEqual(worker.vanished_work_items(), [], "written off: no longer unswept")


class TickTest(Env):
    def test_the_worker_sweeps_inside_its_existing_interval_block_and_survives_a_sweep_crash(self):
        w = worker.Worker()
        calls = []
        with patch.object(state, "pipeline_enabled", return_value=True), \
                patch.object(worker, "sweep_missing_sources", side_effect=lambda: calls.append("src") or 1 / 0), \
                patch.object(worker, "sweep_failed_passes", side_effect=lambda **kw: calls.append("passes") or {}), \
                patch.object(worker, "run_once", side_effect=lambda: calls.append("run") or None), \
                patch.object(documents, "scan", return_value={}):
            w._tick_once()
            self.assertEqual(calls, ["src", "passes", "run"], "a crashing source sweep blinds nothing else")
            calls.clear()
            w._tick_once()
            self.assertEqual(calls, ["run"], "no second clock: it runs only inside the SWEEP_INTERVAL_S block")


class RevivalTest(Env):
    def lose(self, name: str, **kw) -> tuple[str, bytes]:
        item, path = self.drop(name, **kw)
        body = path.read_bytes()
        path.unlink()
        self.sweep_twice()
        self.assertEqual(self.state_of(item), "source_missing")
        return item, body

    def test_the_same_bytes_back_in_inbox_revive_to_the_state_it_left(self):
        for state_ in ("pending", "archived", "transcribed"):
            with self.subTest(state=state_):
                item, body = self.lose(f"{state_}.ogg", state_=state_, backed=state_ != "pending")
                back = self.root / "inbox" / "restored" / f"renamed-{state_}.ogg"
                back.parent.mkdir(exist_ok=True)
                back.write_bytes(body)
                ledger.reconcile_inbox()
                self.assertEqual(self.state_of(item), state_)
                row = self.last(item)
                self.assertEqual((row["from_state"], row["cause_code"]), ("source_missing", "source_restored"))
                self.assertEqual(ledger.connect().execute("SELECT path FROM items WHERE item_id=?",
                                                          (item,)).fetchone()["path"], str(back))
                nxt = worker.next_item()
                self.assertEqual((nxt[0], nxt[2]), (item, "process"), "the worker will pick it up")
                back.unlink()
                ledger.connect().execute("UPDATE items SET state='complete' WHERE item_id=?", (item,))

    def test_a_lost_failed_row_revives_to_pending_like_a_retry(self):
        item, body = self.lose("failedback.ogg", state_="failed")
        self.assertEqual(self.last(item)["from_state"], "failed")
        (self.root / "inbox" / "failedback.ogg").write_bytes(body)
        ledger.reconcile_inbox()
        self.assertEqual(self.state_of(item), "pending", "re-archived and re-transcribed from scratch")
        self.assertEqual(self.last(item)["cause_code"], "source_restored")

    def test_a_copy_outside_the_inbox_does_not_revive(self):
        item, body = self.lose("away.ogg")
        parked = self.root / "skipped" / "away.ogg"
        parked.write_bytes(body)
        ledger.upsert_item(parked, origin="archive")
        self.assertEqual(self.state_of(item), "source_missing")

    def test_a_copy_outside_the_inbox_does_not_repoint_the_row(self):
        # `reconcile --rebuild` registers archive/ too. Re-pointing a source_missing row at a copy
        # there left it "NO audio on disk" for doctor while `wax skip` refused ("on disk again"):
        # a row nobody could clear. The row keeps the path where the loss happened.
        item, body = self.lose("stuck.ogg")
        lost_path = ledger.connect().execute("SELECT path FROM items WHERE item_id=?", (item,)).fetchone()["path"]
        archived = self.root / "archive" / "stuck.ogg"
        archived.write_bytes(body)
        ledger.upsert_item(archived, origin="archive")
        self.assertEqual(ledger.connect().execute("SELECT path FROM items WHERE item_id=?",
                                                  (item,)).fetchone()["path"], lost_path)
        self.assertEqual([r["item_id"] for r in ledger.source_missing_rows()], [item])
        res = worker.skip_item(item)    # still acknowledgeable
        self.assertTrue(res["acknowledged"])

    def test_a_fenced_item_is_not_revived(self):
        item, body = self.lose("fenced.ogg")
        ledger.connect().execute("INSERT INTO item_fences(item_id,split_id,reason,created_at) VALUES(?,?,?,?)",
                                 (item, "split-1", "test", "2026-01-01T00:00:00Z"))
        (self.root / "inbox" / "fenced.ogg").write_bytes(body)
        ledger.reconcile_inbox()
        self.assertEqual(self.state_of(item), "source_missing")

    def test_a_revived_row_is_not_counted_as_minted(self):
        item, body = self.lose("count.ogg")
        (self.root / "inbox" / "count.ogg").write_bytes(body)
        out = ledger.reconcile_inbox()
        self.assertEqual((out["present"], out["minted"]), (1, 0))

    def test_rebuild_inference_keeps_the_state_instead_of_resurrecting_pending(self):
        item, _ = self.lose("rebuild.ogg")
        self.assertIn("source_missing", reconcile.TERMINAL_STATES)
        out = reconcile.infer_states()
        self.assertEqual(self.state_of(item), "source_missing")
        self.assertGreaterEqual(out["states_preserved"], 1)


class AcknowledgeTest(Env):
    def lose(self, name: str, **kw) -> tuple[str, bytes]:
        item, path = self.drop(name, **kw)
        body = path.read_bytes()
        path.unlink()
        self.sweep_twice()
        return item, body

    def test_skip_acknowledges_a_loss_and_moves_nothing(self):
        item, _ = self.lose("lost.ogg")
        files_before = sorted(p.name for p in self.root.rglob("*.ogg"))
        res = worker.skip_item(item)
        self.assertEqual(self.state_of(item), "skipped")
        self.assertEqual((res["state"], res["previous_state"], res["acknowledged"]),
                         ("skipped", "source_missing", True))
        self.assertIn("no audio on disk and no verified S3 copy", res["warning"])
        row = self.last(item)
        self.assertEqual((row["from_state"], row["cause_code"]), ("source_missing", "source_missing_acknowledged"))
        self.assertIn("previous_cause=source_missing", row["evidence"])
        self.assertEqual(files_before, sorted(p.name for p in self.root.rglob("*.ogg")))
        self.assertEqual(ledger.source_missing_rows(), [], "an acknowledged loss leaves the list")

    def test_skip_of_a_restorable_loss_says_nothing_was_lost(self):
        item, _ = self.lose("safe.ogg", state_="archived", backed=True)
        res = worker.skip_item(item)
        self.assertNotIn("warning", res)
        self.assertIn("verified S3 copy exists", res["note"])

    def test_skip_refuses_when_the_audio_is_back_on_disk(self):
        item, body = self.lose("back.ogg")
        row = ledger.connect().execute("SELECT path FROM items WHERE item_id=?", (item,)).fetchone()
        Path(row["path"]).write_bytes(body)
        with self.assertRaisesRegex(RuntimeError, "on disk again"):
            worker.skip_item(item)
        self.assertEqual(self.state_of(item), "source_missing")

    def test_skip_acknowledges_a_loss_whose_path_now_holds_another_recording(self):
        item, path = self.drop("reuse.ogg", body=b"original bytes" * 3)
        path.write_bytes(b"someone else's bytes" * 3)
        other = ledger.upsert_item(path)
        self.sweep_twice()
        self.assertEqual(self.state_of(item), "source_missing")
        res = worker.skip_item(item)
        self.assertTrue(res["acknowledged"])
        self.assertEqual((self.state_of(item), self.state_of(other)), ("skipped", "pending"))
        self.assertTrue(path.exists(), "the other recording is untouched")

    def test_an_acknowledgement_is_reversible_when_the_bytes_come_back(self):
        item, body = self.lose("undo.ogg", state_="archived", backed=True)
        worker.skip_item(item)
        with self.assertRaisesRegex(RuntimeError, "already skipped.*acknowledged"):
            worker.skip_item(item)
        (self.root / "inbox" / "undo.ogg").write_bytes(body)
        ledger.reconcile_inbox()
        self.assertEqual(self.state_of(item), "archived")
        self.assertEqual(self.last(item)["cause_code"], "source_restored")

    def test_an_ordinary_skipped_item_is_not_revived_by_a_redrop(self):
        item, path = self.drop("plain.ogg")
        worker.skip_item(item)
        (self.root / "inbox" / "plain.ogg").write_bytes(b"plain.ogg" * 6)
        ledger.reconcile_inbox()
        self.assertEqual(self.state_of(item), "skipped")

    def test_retry_says_there_is_nothing_to_retry_and_what_to_do(self):
        item, _ = self.lose("noretry.ogg")
        with self.assertRaisesRegex(RuntimeError, r"source_missing.*nothing to retry.*put the same file back"):
            worker.retry_item(item)

    def test_next_item_never_selects_a_source_missing_row(self):
        item, _ = self.lose("never.ogg")
        self.assertIsNone(worker.next_item())


class WorkStatesTest(unittest.TestCase):
    def test_worker_and_ledger_agree_on_the_work_states(self):
        self.assertEqual(worker.WORK_STATES, ledger.WORK_STATES)


class SummaryTest(Env):
    def test_summary_separates_lost_from_restorable_and_fresh_from_old(self):
        lost, lpath = self.drop("lost.ogg")
        old, opath = self.drop("old.ogg")
        safe, spath = self.drop("safe.ogg", state_="archived", backed=True)
        for p in (lpath, opath, spath):
            p.unlink()
        self.sweep_twice()
        ledger.connect().execute("UPDATE transitions SET at='2026-01-01T00:00:00.000Z' WHERE subject=? "
                                 "AND to_state='source_missing'", (old,))
        summary = ledger.source_missing_summary()
        self.assertEqual((summary["count"], summary["lost"], summary["restorable"], summary["fresh"]), (3, 2, 1, 1))
        self.assertGreater(summary["lost_bytes"], 0)
        rows = {r["item_id"]: r for r in ledger.source_missing_rows()}
        self.assertEqual(rows[safe]["cause_code"], "source_in_s3_only")
        self.assertEqual(rows[lost]["previous_state"], "pending")

    def test_summary_is_empty_and_cheap_with_no_source_missing_rows(self):
        self.drop("fine.ogg")
        self.assertEqual(ledger.source_missing_summary()["count"], 0)

    def test_gone_breakdown_tells_safe_from_lost_from_unswept(self):
        safe, spath = self.drop("safe.ogg", state_="complete", backed=True)
        unswept, upath = self.drop("unswept.ogg")
        lost, lpath = self.drop("lost.ogg")
        for p in (spath, upath, lpath):
            p.unlink()
        # only `lost` was swept: the other two keep their state
        ledger.set_item_state(lost, "source_missing", cause="source_missing")
        self.assertEqual(ledger.gone_breakdown(),
                         {"in_s3": 1, "source_missing": 1, "no_copy": 1, "acknowledged": 0, "other": 0})

    def test_an_acknowledged_loss_is_not_counted_as_waiting_to_be_swept(self):
        # `wax skip` turns the row into `skipped`; the sweep never looks at it again, so it must not
        # read as "waxd writes them source_missing on its next sweeps" in `wax items` (214 false lines).
        item, path = self.drop("ack.ogg")
        path.unlink()
        self.sweep_twice()
        worker.skip_item(item)
        self.assertEqual(ledger.gone_breakdown(),
                         {"in_s3": 0, "source_missing": 0, "no_copy": 0, "acknowledged": 1, "other": 0})

    def test_gone_rows_the_sweep_does_not_track_are_not_called_unswept(self):
        # a skipped row with no backup whose file is gone is not `waiting` for anything
        item, path = self.drop("parked.ogg", state_="skipped")
        path.unlink()
        failed, fpath = self.drop("failed.ogg", state_="failed")   # failed + no backup IS swept
        fpath.unlink()
        self.assertEqual(ledger.gone_breakdown(),
                         {"in_s3": 0, "source_missing": 0, "no_copy": 1, "acknowledged": 0, "other": 1})

    def test_next_step_for_both_causes_names_restore_and_acknowledge(self):
        for cause in ("source_missing", "source_in_s3_only"):
            step = ledger.next_step("abc123", cause)
            self.assertIn("put the same file back in inbox/", step)
            self.assertIn("wax skip abc123", step)
            self.assertNotIn("wax retry", step)


if __name__ == "__main__":
    unittest.main()
