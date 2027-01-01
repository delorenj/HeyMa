"""A diarization retry after Wax's own body edits re-renders; it never mistakes them for a human's.

Regression (2026-12-17, item 62aee421, a 40-minute interview): diarization OOMed on attempt 1,
dictionary-correction (ordered after it, never gated) corrected the raw Whisper body, and the
sweep's attempt 2 found a body that no longer hashed to the ASR render, recorded
`skipped`/`human_edits` and logged "diarization completed". Nobody had touched the note.

Hermetic: fake pass executables, no GPU, no model, no network.
"""
import hashlib
import json
import sys
import tempfile
import unittest
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

from wax import diarization_pass, events, frontmatter, ledger, passes, paths, sentinel
from wax.transcriptions import outbox


def sha(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


# A fake body pass: appends a marker line to the current body through compare-and-replace,
# optionally declaring `body_rebuilt` (what diarization says when it re-rendered over Wax edits).
FAKE_PASS = r'''
import hashlib, json, sys
sys.path.insert(0, sys.argv[1])
from pathlib import Path
from wax import frontmatter
md, marker, rebuilt = Path(sys.argv[2]), sys.argv[3], sys.argv[4] == "1"
_, body = frontmatter.read(md)
text = ("REBUILT\n" if rebuilt else body) + marker + "\n"
out = {"wax_ep_version": 1, "body_replace": {"sha256": hashlib.sha256(body.encode()).hexdigest(), "text": text}}
if rebuilt:
    out["body_rebuilt"] = True
print(json.dumps(out))
'''


class Fixture(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.stack = ExitStack()
        for name, value in {"VAR": self.root / "var", "DB": self.root / "var/wax.db",
                            "ARCHIVE": self.root / "archive", "VAULT": self.root / "vault"}.items():
            self.stack.enter_context(patch.object(paths, name, value))
        for directory in (paths.VAR, paths.ARCHIVE, paths.VAULT):
            directory.mkdir(parents=True)
        self.close()
        audio = paths.ARCHIVE / "source.ogg"
        audio.write_bytes(b"preserved source audio")
        self.item = ledger.upsert_item(audio)
        self.md = paths.VAULT / "20261217-134006-rec.md"
        self.asr_body = "\n# Transcription\n\nGood to meet you. Hey, Patrick.\n"
        self.md.write_text(frontmatter.render({"wax-item-id": self.item}, self.asr_body))
        _, read_back = frontmatter.read(self.md)
        ledger.connect().execute(
            "INSERT INTO transcripts(item_id,md_path,audio_duration,asr_path,body_sha256,wax_body_sha256,created_at) "
            "VALUES(?,?,?,?,?,?,?)",
            (self.item, str(self.md), 60, str(self.root / "asr.json"), sha(read_back), sha(read_back),
             sentinel.utcnow()))
        ledger.connect().execute("INSERT INTO backups VALUES(?,?,?,?,?,?)",
                                 (self.item, "day/source.ogg", "recordings", audio.stat().st_size,
                                  sentinel.utcnow(), "size+md5"))
        self.stack.enter_context(patch.object(passes, "_run_frontmatters"))
        self.stack.enter_context(patch.object(events, "emit_ep_requested", return_value="command-id"))
        self.stack.enter_context(patch.object(events, "emit"))
        self.stack.enter_context(patch.object(passes, "_capture"))

    def close(self):
        conn = getattr(ledger._local, "conn", None)
        if conn:
            conn.close()
            del ledger._local.conn

    def tearDown(self):
        self.close()
        self.stack.close()
        self.temp.cleanup()

    def body(self) -> str:
        return frontmatter.read(passes.md_for(self.item))[1]


class WaxBodyDigestsTest(Fixture):
    def test_a_pass_body_write_is_vouched_for(self):
        script = self.root / "fake.py"
        script.write_text(FAKE_PASS)
        src = str(Path(passes.__file__).resolve().parents[1])
        ep = {"slug": "dictionary-correction", "enabled": True, "auto": True, "version": 1,
              "body_mutation": "compare-and-replace",
              "command": [sys.executable, str(script), src, "{md_path}", "corrected", "0"]}
        with patch.object(passes, "registry", return_value={"dictionary-correction": ep}):
            self.assertEqual(passes.run(self.item, "dictionary-correction")["state"], "completed")
        self.assertIn(sha(self.body()), ledger.wax_body_digests(self.item))
        # The ASR render stays vouched for too, and a human's text never is.
        self.assertIn(ledger.connect().execute(
            "SELECT body_sha256 FROM transcripts WHERE item_id=?", (self.item,)).fetchone()[0],
            ledger.wax_body_digests(self.item))
        self.assertNotIn(sha(self.body() + "my own words\n"), ledger.wax_body_digests(self.item))

    def test_a_pass_editing_around_human_text_does_not_launder_it(self):
        # A human added a paragraph; dictionary-correction then fixed a word around it.
        fm, body = frontmatter.read(self.md)
        self.md.write_text(frontmatter.render(fm, body + "My own paragraph.\n"))
        before = ledger.wax_body_digests(self.item)
        script = self.root / "fake.py"
        script.write_text(FAKE_PASS)
        src = str(Path(passes.__file__).resolve().parents[1])
        ep = {"slug": "dictionary-correction", "enabled": True, "auto": True, "version": 1,
              "body_mutation": "compare-and-replace",
              "command": [sys.executable, str(script), src, "{md_path}", "corrected", "0"]}
        with patch.object(passes, "registry", return_value={"dictionary-correction": ep}):
            self.assertEqual(passes.run(self.item, "dictionary-correction")["state"], "completed")
        self.assertIn("My own paragraph.", self.body())
        self.assertEqual(ledger.wax_body_digests(self.item), before)
        self.assertNotIn(sha(self.body()), ledger.wax_body_digests(self.item))

    def test_rows_older_than_the_column_vouch_only_for_the_asr_render(self):
        # Snapshots never record the body a pass started from, so they cannot prove it was Wax's.
        ledger.connect().execute("UPDATE transcripts SET wax_body_sha256=NULL WHERE item_id=?", (self.item,))
        outbox._ensure()
        ledger.connect().execute(
            "INSERT INTO transcript_snapshots(seq,item_id,kind,idempotency_key,note_text,payload,created_at) "
            "VALUES(1,?,'version','k1',?,?,'t')",
            (self.item, frontmatter.render({"x": 1}, "\ncorrected\n"),
             json.dumps({"producer_kind": "pass", "pass": {"changed_fields": ["transcript.body"]}})))
        self.assertEqual(ledger.wax_body_digests(self.item), {sha(frontmatter.read(self.md)[1])})

    def test_unknown_item_and_missing_snapshot_table_are_empty_not_errors(self):
        self.assertEqual(ledger.wax_body_digests("nope"), set())
        ledger.connect().execute("UPDATE transcripts SET wax_body_sha256=NULL WHERE item_id=?", (self.item,))
        self.assertEqual(len(ledger.wax_body_digests(self.item)), 1)


class _PastTheGate(Exception):
    pass


class DiarizationGateTest(Fixture):
    def setUp(self):
        super().setUp()
        source = ledger.connect().execute("SELECT sha256 FROM items WHERE item_id=?", (self.item,)).fetchone()[0]
        (self.root / "asr.json").write_text(json.dumps({"version": 1, "source_sha256": source,
                                                       "result": {"segments": []}}))
        # Past the human-edit gate, build_result loads the ASR renderer: stop there.
        self.stack.enter_context(patch.object(diarization_pass.importlib.util, "spec_from_file_location",
                                              side_effect=_PastTheGate))

    def rewrite(self, body):
        fm, _ = frontmatter.read(self.md)
        self.md.write_text(frontmatter.render(fm, body))

    def test_untouched_asr_body_diarizes(self):
        with self.assertRaises(_PastTheGate):
            diarization_pass.build_result(self.md, self.item)

    def test_a_wax_corrected_body_is_rerendered_not_skipped(self):
        self.rewrite("\n# Transcription\n\nGood to meet you. Hey, Patrick (corrected).\n")
        ledger.record_wax_body(self.item, sha(frontmatter.read(self.md)[1]))
        with self.assertRaises(_PastTheGate):
            diarization_pass.build_result(self.md, self.item)

    def test_a_human_edit_is_still_preserved(self):
        self.rewrite("\n# Transcription\n\nI rewrote this by hand.\n")
        self.assertEqual(diarization_pass.build_result(self.md, self.item)["reason_code"], "human_edits")


class RerunDisplacedTest(Fixture):
    def setUp(self):
        super().setUp()
        script = self.root / "fake.py"
        script.write_text(FAKE_PASS)
        src = str(Path(passes.__file__).resolve().parents[1])

        def ep(slug, marker, rebuilt="0", after=(), body=True):
            out = {"slug": slug, "enabled": True, "auto": True, "version": 1, "after": list(after),
                   "command": [sys.executable, str(script), src, "{md_path}", marker, rebuilt]}
            if body:
                out["body_mutation"] = "compare-and-replace"
            return out

        self.registry = {
            "diarization": ep("diarization", "speakers", "{rebuilt}"),
            "dictionary-correction": ep("dictionary-correction", "corrected", after=["diarization"]),
            "voice-id": ep("voice-id", "named", after=["dictionary-correction"]),
            "title-slug": ep("title-slug", "titled", after=["dictionary-correction"], body=False),
        }
        self.stack.enter_context(patch.object(passes, "registry", side_effect=lambda: self.registry))

    def run_pass(self, slug, rebuilt):
        argv = self.registry["diarization"]["command"]
        with patch.dict(self.registry["diarization"], command=[a.replace("{rebuilt}", rebuilt) for a in argv]):
            return passes.run(self.item, slug)

    def test_late_rebuild_reruns_displaced_body_passes_in_order(self):
        # Attempt 1 of diarization failed (not recorded here); the walk went on.
        for slug in ("dictionary-correction", "voice-id"):
            self.assertEqual(passes.run(self.item, slug)["state"], "completed")
        result = self.run_pass("diarization", "1")
        self.assertEqual(result["state"], "completed")
        self.assertEqual([r["ep_slug"] for r in result["rerun_displaced"]], ["dictionary-correction", "voice-id"])
        self.assertEqual(self.body(), "REBUILT\nspeakers\ncorrected\nnamed\n")
        attempts = dict(ledger.connect().execute(
            "SELECT ep_slug, attempt FROM passes WHERE item_id=?", (self.item,)).fetchall())
        self.assertEqual((attempts["dictionary-correction"], attempts["voice-id"]), (2, 2))

    def test_in_order_walk_reruns_nothing(self):
        result = self.run_pass("diarization", "0")
        self.assertNotIn("rerun_displaced", result)
        self.assertEqual(passes.run(self.item, "dictionary-correction")["state"], "completed")
        self.assertNotIn("rerun_displaced", passes.run(self.item, "dictionary-correction"))

    def test_body_passes_outside_the_ordering_are_rerun_too(self):
        # An October plan predates dictionary-correction/voice-id ordering: they ran outside it.
        self.registry["voice-id"]["after"] = []
        for slug in ("voice-id", "dictionary-correction"):
            self.assertEqual(passes.run(self.item, slug)["state"], "completed")
        result = self.run_pass("diarization", "1")
        self.assertEqual(sorted(r["ep_slug"] for r in result["rerun_displaced"]),
                         ["dictionary-correction", "voice-id"])
        self.assertEqual(sorted(self.body().splitlines()[2:]), ["corrected", "named"])

    def test_a_displaced_pass_that_cannot_rerun_is_left_failed_not_completed(self):
        self.assertEqual(passes.run(self.item, "dictionary-correction")["state"], "completed")
        self.assertEqual(passes.run(self.item, "voice-id")["state"], "completed")
        # voice-id is switched off in the registry now: its erased edit must stay visible.
        self.registry["voice-id"]["enabled"] = False
        result = self.run_pass("diarization", "1")
        self.assertEqual([r["ep_slug"] for r in result["rerun_displaced"]], ["dictionary-correction"])
        row = ledger.connect().execute(
            "SELECT state, reason_code, attempt FROM passes WHERE item_id=? AND ep_slug='voice-id'",
            (self.item,)).fetchone()
        self.assertEqual(tuple(row), ("failed", "body_rebuilt", 1))

    def test_a_crash_mid_cascade_leaves_the_displaced_rows_for_the_sweep(self):
        for slug in ("dictionary-correction", "voice-id"):
            passes.run(self.item, slug)
        real = passes.run

        def crash(item_id, slug, **kw):
            if kw.get("rerun_displaced") is False:
                raise KeyboardInterrupt("waxd killed")
            return real(item_id, slug, **kw)

        with patch.object(passes, "run", side_effect=crash), self.assertRaises(KeyboardInterrupt):
            self.run_pass("diarization", "1")
        states = dict(ledger.connect().execute(
            "SELECT ep_slug, reason_code FROM passes WHERE item_id=? AND state='failed'", (self.item,)).fetchall())
        self.assertEqual(states, {"dictionary-correction": "body_rebuilt", "voice-id": "body_rebuilt"})

    def test_read_only_and_never_run_successors_are_left_alone(self):
        self.assertEqual(passes.run(self.item, "dictionary-correction")["state"], "completed")
        result = self.run_pass("diarization", "1")
        self.assertEqual([r["ep_slug"] for r in result["rerun_displaced"]], ["dictionary-correction"])
        self.assertIsNone(ledger.connect().execute(
            "SELECT 1 FROM passes WHERE item_id=? AND ep_slug IN ('voice-id','title-slug')",
            (self.item,)).fetchone())


if __name__ == "__main__":
    unittest.main()
