"""Private voices (wax.privacy): who is on a recording decides which outside AI may see it.

Hermetic: made-up fingerprints, a temporary ledger and fake pass executables that write down the
environment they were given. Nothing is sent anywhere.
"""
import json
import tempfile
import unittest
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

import numpy as np

from wax import events, frontmatter, jev, ledger, passes, paths, privacy, provider, sentinel, voice_id_pass, voiceprint, voices

ROUTE = {"deepinfra": {"api_base": "https://deepinfra.test/v1", "model": "open/model", "key_op": "op://V/I/f"}}


def unit(seed: int) -> np.ndarray:
    return voiceprint.normalize(np.random.default_rng(seed).standard_normal(voiceprint.DIM).astype(np.float32))


def near(vec: np.ndarray, noise: float, seed: int) -> np.ndarray:
    return voiceprint.normalize(vec + noise * unit(10_000 + seed))


PAT, OTHER = unit(1), unit(2)


def windows(vec: np.ndarray, n: int = 12) -> np.ndarray:
    return np.stack([near(vec, 0.5, s) for s in range(n)])


class PrivacyCase(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.stack = ExitStack()
        for name, value in {"VAR": self.root / "var", "DB": self.root / "var/wax.db",
                            "ARCHIVE": self.root / "archive", "VAULT": self.root / "vault"}.items():
            self.stack.enter_context(patch.object(paths, name, value))
        self.stack.enter_context(patch.object(voices, "VOICES_DIR", self.root / "voices"))
        self.stack.enter_context(patch.object(voices, "LOCK", self.root / "var/voices.lock"))
        zero = np.zeros(voiceprint.DIM, np.float32)
        self.stack.enter_context(patch.object(voiceprint, "_means", {"call": zero, "room": zero}))
        for directory in (paths.VAR, paths.ARCHIVE, paths.VAULT):
            directory.mkdir(parents=True)
        self.close()
        self.route = self.root / "private-route.json"
        self.route.write_text(json.dumps(ROUTE))
        self.stack.enter_context(patch.object(privacy, "ROUTE_FILE", self.route))
        for target, name in ((passes, "_run_frontmatters"), (passes, "_capture"), (passes, "_emit_exhausted"),
                             (events, "emit_ep_requested"), (events, "emit")):
            self.stack.enter_context(patch.object(target, name, return_value="command-id"))
        self.conn = privacy.connect()
        self.item, self.md = self.recording("source")
        self.seen = self.root / "seen.json"
        spy = self.root / "spy"
        spy.write_text("#!/usr/bin/python3\nimport json,os\n"
                       f"json.dump(dict(os.environ), open({str(self.seen)!r}, 'w'))\n"
                       "print(json.dumps({'wax_ep_version': 1}))\n")
        spy.chmod(0o755)
        self.spy = str(spy)
        self.listened = self.stack.enter_context(
            patch.object(privacy, "_embed", return_value={"all": windows(PAT)}))

    def close(self):
        conn = getattr(ledger._local, "conn", None)
        if conn:
            conn.close()
            del ledger._local.conn

    def tearDown(self):
        self.close()
        self.stack.close()
        self.temp.cleanup()

    def recording(self, stem: str):
        audio = paths.ARCHIVE / f"{stem}.ogg"
        audio.write_bytes(stem.encode())
        item = ledger.upsert_item(audio)
        md = paths.VAULT / f"{stem}.md"
        md.write_text(frontmatter.render({"wax-item-id": item}, "\n# Transcription\n\nHi.\n"))
        ledger.connect().execute("INSERT INTO transcripts(item_id,md_path,audio_duration,created_at) VALUES(?,?,?,?)",
                                 (item, str(md), 60, sentinel.utcnow()))
        return item, md

    def voice(self, name: str, vec: np.ndarray, rule: str | None, domain: str = "room") -> str:
        v = voices.register(self.conn, item_id="earlier", label=name, domain=domain, seconds=60, vec=vec, name=name,
                            note=f"---\nname: {name}\nstatus: named\n---\n")
        if rule:
            privacy.set_rule(self.conn, v.voice_id, rule)
        return v.voice_id

    def run_pass(self, slug: str, item: str | None = None, **env):
        self.seen.unlink(missing_ok=True)
        ep = {"slug": slug, "version": 1, "command": [self.spy], "capabilities": ["audio", "document"], "env": env}
        return passes.run(item or self.item, slug, definition=ep)

    def env(self) -> dict:
        return json.loads(self.seen.read_text())


class GateTest(PrivacyCase):
    def test_no_private_voice_registered_checks_nothing(self):
        self.voice("Ann", PAT, None)
        self.assertEqual(self.run_pass("title-slug", WAX_TITLE_MODEL="usual")["state"], "completed")
        self.assertEqual(self.env()["WAX_TITLE_MODEL"], "usual")
        self.listened.assert_not_called()

    def test_none_stops_every_outside_pass_and_keeps_local_ones(self):
        vid = self.voice("Pat", PAT, "none")
        for slug in ("classification", "dictionary-correction", "project-extraction", "domain-extraction",
                     "title-slug", "summarize", "ticketable", "a-pass-nobody-described"):
            got = self.run_pass(slug)
            self.assertEqual((got["state"], got["reason_code"]), ("skipped", "private_voice"), slug)
            self.assertFalse(self.seen.exists(), slug)
        for slug in ("clipboard-copy", "diarization", "frontmatter-stamp", "call-metadata"):
            self.assertEqual(self.run_pass(slug)["state"], "completed", slug)
        self.assertEqual(self.run_pass("voice-id", WAX_VOICE_CONTEXT="1")["state"], "completed")
        self.assertEqual(self.env()["WAX_VOICE_CONTEXT"], "0")
        self.assertEqual(self.listened.call_count, 1)  # one check per recording
        self.assertEqual(frontmatter.read(self.md)[0]["outside-ai"], "none")
        row = self.conn.execute("SELECT voices FROM item_privacy WHERE item_id=?", (self.item,)).fetchone()
        self.assertEqual(json.loads(row["voices"]), [vid])

    def test_someone_else_runs_as_usual_and_is_checked_once(self):
        self.voice("Pat", PAT, "none")
        self.listened.return_value = {"all": windows(OTHER)}
        for _ in range(2):
            self.assertEqual(self.run_pass("title-slug")["state"], "completed")
        self.assertEqual(self.listened.call_count, 1)
        self.assertNotIn("outside-ai", frontmatter.read(self.md)[0])

    def test_a_new_private_voice_reopens_the_question(self):
        self.voice("Pat", PAT, "none")
        self.listened.return_value = {"all": windows(OTHER)}
        self.assertEqual(self.run_pass("title-slug")["state"], "completed")
        self.voice("Oli", OTHER, "none")
        self.assertEqual(self.run_pass("title-slug")["reason_code"], "private_voice")

    def test_deepinfra_is_the_only_route(self):
        self.voice("Pat", PAT, "deepinfra")
        with patch.dict("os.environ", {"WAX_TITLE_API_KEY": "house", "WAX_JEV_API_KEY": "house"}):
            self.run_pass("title-slug", WAX_TITLE_API_BASE="https://usual/v1", WAX_TITLE_MODEL="auto/fast",
                          WAX_TITLE_MODEL_FALLBACKS="a,b", WAX_TITLE_API_KEY_OP="op://house")
            env = self.env()
            self.assertEqual((env["WAX_TITLE_API_BASE"], env["WAX_TITLE_MODEL"], env["WAX_TITLE_MODEL_FALLBACKS"],
                              env["WAX_TITLE_API_KEY_OP"]), ("https://deepinfra.test/v1", "open/model", "", "op://V/I/f"))
            self.assertNotIn("WAX_TITLE_API_KEY", env)
            for slug in ("classification", "dictionary-correction", "project-extraction", "domain-extraction", "voice-id"):
                self.run_pass(slug, WAX_JEV_URL="https://jev.usual", WAX_JEV_API_KEY_OP="op://house")
                env = self.env()
                self.assertEqual((env["WAX_JEV_URL"], env["WAX_JEV_MODEL"], env["WAX_JEV_API_KEY_OP"],
                                  env["WAX_VOICE_JEV_API_KEY_OP"]),
                                 ("chat+https://deepinfra.test/v1", "open/model", "op://V/I/f", "op://V/I/f"), slug)
                self.assertNotIn("WAX_JEV_API_KEY", env)
        self.assertEqual(self.run_pass("a-pass-nobody-described")["reason_code"], "private_voice")

    def test_deepinfra_without_a_key_sends_nothing(self):
        self.voice("Pat", PAT, "deepinfra")
        self.route.write_text(json.dumps({"deepinfra": {**ROUTE["deepinfra"], "key_op": ""}}))
        self.assertEqual(self.run_pass("title-slug")["reason_code"], "private_voice")
        with self.assertRaises(ValueError):
            self.voice("Kim", OTHER, "deepinfra")

    def test_two_private_voices_get_the_stricter_rule(self):
        self.voice("Pat", PAT, "deepinfra")
        self.voice("Oli", OTHER, "none")
        self.listened.return_value = {"all": np.concatenate([windows(PAT), windows(OTHER)])}
        self.assertEqual(self.run_pass("title-slug")["reason_code"], "private_voice")

    def test_a_rule_change_applies_without_listening_again(self):
        vid = self.voice("Pat", PAT, "none")
        self.assertEqual(self.run_pass("title-slug")["state"], "skipped")
        privacy.set_rule(self.conn, vid, "deepinfra")
        self.assertEqual(self.run_pass("title-slug")["state"], "completed")
        self.assertEqual(self.env()["WAX_TITLE_MODEL"], "open/model")
        self.assertEqual(self.listened.call_count, 1)

    def test_a_check_that_cannot_run_holds_the_pass(self):
        self.voice("Pat", PAT, "none")
        self.listened.side_effect = privacy.CheckFailed("no venv")
        got = self.run_pass("title-slug")
        self.assertEqual((got["state"], got["reason_code"]), ("failed", "privacy_check_failed"))
        self.assertFalse(self.seen.exists())
        self.listened.side_effect = None
        self.assertEqual(self.run_pass("title-slug")["reason_code"], "private_voice")

    def test_missing_audio_uses_the_stored_fingerprints_or_holds(self):
        self.voice("Pat", PAT, "none")
        (paths.ARCHIVE / "source.ogg").unlink()
        self.assertEqual(self.run_pass("title-slug")["reason_code"], "privacy_check_failed")
        voices.record_sighting(self.conn, item_id=self.item, label="Speaker 1", rendered="Speaker 1", voice_id=None,
                               verdict="uncertain", score=0.5, runner_up=None, domain="room", seconds=60,
                               vec=near(PAT, 0.3, 5))
        self.assertEqual(self.run_pass("title-slug")["reason_code"], "private_voice")
        self.listened.assert_not_called()

    def test_caller_id_and_a_later_sighting_are_enough(self):
        vid = self.voice("Pat Doe", PAT, "none")
        frontmatter.merge(self.md, {"call-remote-name": "pat doe"})
        self.assertEqual(self.run_pass("classification")["reason_code"], "private_voice")
        item, _ = self.recording("second")
        self.listened.return_value = {"all": windows(OTHER)}
        self.assertEqual(self.run_pass("classification", item)["state"], "completed")
        voices.record_sighting(self.conn, item_id=item, label="Speaker 1", rendered="Pat Doe", voice_id=vid,
                               verdict="matched", score=0.7, runner_up=None, domain="room", seconds=9, vec=None)
        self.assertEqual(self.run_pass("title-slug", item)["reason_code"], "private_voice")
        self.listened.assert_called_once()

    def test_an_unreadable_rule_is_the_strictest(self):
        vid = self.voice("Pat", PAT, "none")
        frontmatter.merge(self.root / "voices" / f"{vid}.md", {"outside-ai": "depinfra"})
        self.assertEqual(self.run_pass("title-slug")["reason_code"], "private_voice")

    def test_a_private_transcript_stays_private_as_a_document(self):
        vid = self.voice("Pat", PAT, "none")
        for fm in ({"voices": [f"[[{vid}|Pat]]"]}, {"outside-ai": "none"}):
            note = self.root / "note.md"
            note.write_text(frontmatter.render(fm, "\nText.\n"))
            self.assertEqual(privacy.gate("doc-1", "summarize", note, document=True).action, "skip")
        note.write_text(frontmatter.render({}, "\nText.\n"))
        self.assertEqual(privacy.gate("doc-1", "summarize", note, document=True), privacy.RUN)

    def test_every_live_pass_is_described(self):
        live = {slug for slug, ep in passes.registry().items() if ep.get("enabled")}
        self.assertEqual(live - set(privacy.OUTSIDE), set(), "say in wax/privacy.py what this pass sends out")


class ScoreTest(PrivacyCase):
    def test_bars_by_channel(self):
        half = near(PAT, 1.9, 3)  # about 0.47 to Pat: a phone line against a desk voice
        private = {"v": (voices.Voice("v", "Pat", "named", Path("x"), [("room", PAT)]), "none")}
        probe = {"a": np.stack([half] * 3)}
        self.assertTrue(privacy.BAR_CROSS <= float(half @ PAT) < privacy.BAR)
        self.assertEqual(list(privacy.heard(probe, "call", private)), ["v"])
        self.assertEqual(privacy.heard(probe, "room", private), {})

    def test_one_window_with_many_exemplars_counts_once(self):
        private = {"v": (voices.Voice("v", "Pat", "named", Path("x"), [("room", PAT)] * 5), "none")}
        probe = {"a": np.stack([PAT, *(unit(50 + i) for i in range(9))])}
        self.assertEqual(privacy.heard(probe, "room", private), {})


class RegistryTest(PrivacyCase):
    def test_enroll_writes_no_words_and_no_clip(self):
        voices.record_sighting(self.conn, item_id=self.item, label="Speaker 2", rendered="Speaker 2", voice_id=None,
                               verdict="uncertain", score=0.4, runner_up=None, domain="room", seconds=400, vec=PAT)
        voice = voices.enroll(self.conn, name="Pat", item_id=self.item, label="Speaker 2")
        self.assertEqual(sorted(p.name for p in (self.root / "voices").iterdir()), [f"{voice.voice_id}.md"])
        self.assertNotIn(">", voice.note_path.read_text())
        self.assertEqual(voices.load(self.conn)[voice.voice_id].name, "Pat")
        for args in ({"label": "Speaker 2", "name": "Sam"}, {"label": "Speaker 9", "name": "Sam"}):
            with self.assertRaises(ValueError):
                voices.enroll(self.conn, item_id=self.item, **args)

    def test_a_merge_keeps_the_rule(self):
        keep, drop = self.voice("Pat", PAT, None), self.voice("Patrick", near(PAT, 0.9, 2), "none")
        voices.merge(self.conn, keep, drop)
        self.assertEqual(list(privacy.private_voices(self.conn)), [keep])

    def test_a_private_voice_is_never_put_to_the_context_step(self):
        self.voice("Pat", PAT, "none")
        prints = {"Speaker 1": {"vec": near(PAT, 1.2, 1), "seconds": 60.0, "consistency": 0.8}}
        settings = voice_id_pass.voice_context.Settings(enabled=True)
        decide = lambda _label: voiceprint.Decision("uncertain", None, None, False, voiceprint.NO_MATCH)
        with patch.object(voice_id_pass.voice_context, "ask") as ask:
            got = voice_id_pass._context({}, "", ["Speaker 1"], prints, {}, decide, voices.load(self.conn), self.conn,
                                         "x", "room", "Me", voiceprint.Thresholds(), settings)
        ask.assert_not_called()
        self.assertEqual(got, ({}, {}))


class JevByChatTest(unittest.TestCase):
    QUESTIONS = {"is it/odd name?": jev.noul("?", "yes", "no"), "kind": jev.choice("?", {"a": "A", "b b": "B"}),
                 "level": jev.score("?", ["low", "mid", "high"])}

    def ask(self, value):
        with patch.object(provider, "chat_json", return_value=value) as call, \
                patch.object(provider, "post_json", side_effect=AssertionError("went to Jev")):
            return jev.decide({"t": "words"}, self.QUESTIONS, key="k", model="m", url="chat+https://x/v1"), call

    def test_answers_come_back_in_jevs_shape(self):
        decision, call = self.ask({"q1": 0.9, "q2": {"a": 0.2, "b b": 0.6}, "q3": 1.5})
        self.assertEqual(call.call_args.kwargs["base"], "https://x/v1")
        self.assertEqual(decision.noul("is it/odd name?"), 0.9)
        self.assertEqual(decision.answers["kind"]["choice"], "b b")
        self.assertAlmostEqual(decision.answers["kind"]["probabilities"]["a"], 0.25)
        self.assertEqual(decision.answers["level"]["score"], 1.5)

    def test_nonsense_is_refused_not_read_as_no(self):
        good = {"q1": 0.9, "q2": {"a": 1, "b b": 0}, "q3": 1}
        for bad in ({"q1": 7}, {"q1": None}, {"q2": {"c": 1}}, {"q2": {"a": 0, "b b": 0}}, {"q3": 9}):
            with self.assertRaises(provider.ProviderError, msg=str(bad)):
                self.ask({**good, **bad})


if __name__ == "__main__":
    unittest.main()
