"""domain-extraction: project-extraction's sibling over the registry's `domains` map.

The shared core (windowing, thresholds, preserve/skip/fail-loud) is covered in depth by
project_extraction_test.py; these tests pin what is domain-specific: the candidate source, the
frontmatter keys, the no_domains skip, evidence (classifier, declared_for_projects) and the
registration in the registry and both standard graphs.
"""

import importlib.util
import io
import json
import os
import subprocess
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from importlib.machinery import SourceFileLoader
from pathlib import Path
from unittest.mock import patch

from wax import jev, passes, pjregistry, provider

from project_extraction_test import FakeJev, TRANSCRIPT, GENERIC, closed_port, text_of, too_large

COMPONENT_ROOT = next(
    parent for parent in Path(__file__).resolve().parents
    if (parent / "pyproject.toml").is_file()
)
SCRIPT = COMPONENT_ROOT / "config" / "passes.d" / "bin" / "domain-extraction"
LOADER = SourceFileLoader("wax_domain_extraction_pass", str(SCRIPT))
SPEC = importlib.util.spec_from_loader(LOADER.name, LOADER)
DE = importlib.util.module_from_spec(SPEC)
LOADER.exec_module(DE)


def domain(did, name, about, *, specialist=None, aliases=(), projects=(), **extra):
    return {"project_id": did, "slug": did, "name": name, "description": "", "repo_path": f"/home/u/code/{did}",
            "status": "active", "kind": "domain", "ticket_provider": {"type": "none"}, "agents": {},
            "domain": {"specialist": specialist, "about": about, "aliases": list(aliases),
                       "projects": list(projects)}, **extra}


REGISTRY = {"schema_version": 1, "projects": {"bb": {"project_id": "bb", "name": "Bloodbank"}}, "domains": {
    "3d-art": domain("3d-art", "3D Art", "Blender modelling, rigging and Roblox avatars.", specialist="bluey",
                     aliases=["blender", "3d model"], projects=["greeninbetween", "tolt"],
                     secrets={"materialize_env": "SECRET-ENV-VALUE"}),
    "marketing": domain("marketing", "Marketing", "Positioning, launch copy and audience.",
                        specialist="peggy-olson", projects=["greeninbetween"]),
    "product": domain("product", "Product", "What to build and what to charge.", specialist="steve-jobs",
                      projects=["greeninbetween"]),
    "sales": domain("sales", "Sales", "Outbound and deal positions.", projects=["retired-project"]),
}}


class DomainExtractionTest(unittest.TestCase):
    def setUp(self):
        provider._NOTES.clear()
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        env = patch.dict(os.environ, {"WAX_DOMAIN_MIN_P": "0.6", "WAX_DOMAIN_MIN_P_LONG": "0.75",
                                      "WAX_JEV_MODEL": "", "WAX_JEV_URL": ""})
        env.start()
        self.addCleanup(env.stop)
        self.addCleanup(provider._NOTES.clear)

    def note(self, text: str, name: str = "note.md") -> Path:
        path = self.root / name
        path.write_text(text)
        return path

    def patched(self, fake, registry=REGISTRY):
        fetch = (patch.object(DE.pjregistry, "fetch_registry", side_effect=registry)
                 if isinstance(registry, Exception) else
                 patch.object(DE.pjregistry, "fetch_registry", return_value=registry))
        return fetch, patch.object(DE.provider, "resolve_key", return_value="test-key"), \
            patch.object(DE.jev, "decide", side_effect=fake)

    def build(self, md: Path, *outcomes, registry=REGISTRY):
        fake = FakeJev(*outcomes)
        fetch, key, decide = self.patched(fake, registry)
        with fetch as fetched, key, decide:
            result = DE.build_result(md)
        return result, fake, fetched

    def run_main(self, md: Path, *outcomes, registry=REGISTRY):
        fake = FakeJev(*outcomes)
        fetch, key, decide = self.patched(fake, registry)
        stdout, stderr = io.StringIO(), io.StringIO()
        with fetch, key, decide, redirect_stdout(stdout), redirect_stderr(stderr):
            code = DE.main([str(md), "item-1"])
        return code, stdout.getvalue(), stderr.getvalue(), fake

    def test_one_core_serves_a_generic_document_and_a_diarized_transcript(self):
        outcome = {"3d-art": 0.93, "product": 0.71, "marketing": 0.45, "sales": 0.1}
        for fixture in (GENERIC, TRANSCRIPT):
            with self.subTest(fixture=fixture[:30]):
                result, fake, _ = self.build(self.note(fixture), outcome)
                self.assertEqual(result["wax_ep_version"], 1)
                self.assertEqual(result["frontmatter"], {"domain-ids": ["3d-art", "product"],
                                                         "domains": ["3D Art", "Product"]})
                evidence = result["evidence"]
                self.assertEqual(evidence["probabilities"], {"3d-art": 0.93, "product": 0.71, "marketing": 0.45})
                self.assertEqual((evidence["threshold"], evidence["windows"], evidence["candidates"]), (0.6, 1, 4))
                self.assertEqual(evidence["classifier"], "domain-extraction:v1")
                sent = fake.calls[0]["state"]
                self.assertEqual(set(sent), {"transcript"})
                for absent in ("# Transcription:", "wax-item-id", "classification:"):
                    self.assertNotIn(absent, sent["transcript"])

    def test_no_bare_domain_key_is_ever_written(self):
        result, _, _ = self.build(self.note(TRANSCRIPT), {"3d-art": 0.9})
        self.assertEqual(set(result["frontmatter"]), {"domain-ids", "domains"})
        preserved, _, _ = self.build(self.note("---\ndomain-ids: [product]\n---\nBody.\n", "kept.md"))
        self.assertEqual(set(preserved["frontmatter"]), {"domain-ids", "domains"})

    def test_one_question_per_domain_candidate_from_the_domains_map_only(self):
        _, fake, _ = self.build(self.note(TRANSCRIPT), {})
        questions = fake.calls[0]["questions"]
        self.assertEqual(list(questions), ["3d-art", "marketing", "product", "sales"])
        self.assertNotIn("bb", questions)   # a project is not a domain candidate
        self.assertTrue(all(q["type"] == "noul" and set(q["criteria"]) == {"true", "false"}
                            for q in questions.values()))
        art = questions["3d-art"]["instructions"]
        self.assertIn('"3D Art" (domain id: 3d-art)', art)
        self.assertIn("Also known as: blender, 3d model.", art)
        self.assertIn("What it covers: Blender modelling, rigging and Roblox avatars.", art)
        encoded = json.dumps(questions)
        self.assertNotIn("SECRET-ENV-VALUE", encoded)
        self.assertNotIn("bluey", encoded)   # the specialist is routing data, not classifier text
        self.assertNotIn("for example", encoded.lower())

    def test_declared_edges_are_evidence_only_and_never_move_a_score(self):
        md = self.note("---\nproject-ids: [greeninbetween]\n---\nMeeting about models.\n")
        outcome = {"3d-art": 0.5, "marketing": 0.65, "sales": 0.62}
        result, _, _ = self.build(md, outcome)
        # `sales` is declared only for a retired project; it is accepted on its own score.
        self.assertEqual(result["frontmatter"]["domain-ids"], ["marketing", "sales"])
        self.assertEqual(result["evidence"]["declared_for_projects"], ["3d-art", "marketing", "product"])
        unrelated, _, _ = self.build(self.note("---\nproject-ids: [bb]\n---\nBody about models.\n", "bb.md"), outcome)
        self.assertEqual(unrelated["evidence"]["declared_for_projects"], [])
        self.assertEqual(unrelated["frontmatter"]["domain-ids"], result["frontmatter"]["domain-ids"])
        none, _, _ = self.build(self.note(TRANSCRIPT, "none.md"), outcome)
        self.assertEqual(none["evidence"]["declared_for_projects"], [])
        garbled = self.note("---\nproject-ids: bb\n---\nBody about models.\n", "garbled.md")
        self.assertEqual(self.build(garbled, outcome)[0]["evidence"]["declared_for_projects"], [])

    def test_threshold_is_stricter_above_thirty_thousand_chars(self):
        for length, expected_threshold, expected in ((30_000, 0.6, ["product"]), (30_001, 0.75, [])):
            with self.subTest(length=length):
                result, _, _ = self.build(self.note(f"---\ntitle: t\n---\n{text_of(length)}"), {"product": 0.7})
                self.assertEqual(result["evidence"]["threshold"], expected_threshold)
                self.assertEqual(result["frontmatter"]["domain-ids"], expected)

    def test_accepted_domains_are_ranked_then_capped(self):
        registry = {"schema_version": 1, "projects": {}, "domains": {
            f"d{i:02d}": domain(f"d{i:02d}", f"Domain {i}", "x") for i in range(10)}}
        probabilities = {"d00": 0.7, "d01": 0.9, "d02": 0.9, "d03": 0.61, "d04": 0.99, "d05": 0.8,
                         "d06": 0.65, "d07": 0.75, "d08": 0.62, "d09": 0.6}
        result, _, _ = self.build(self.note(GENERIC), probabilities, registry=registry)
        self.assertEqual(result["frontmatter"]["domain-ids"],
                         ["d04", "d01", "d02", "d05", "d07", "d00", "d06", "d08"])
        self.assertEqual(result["frontmatter"]["domains"][0], "Domain 4")

    def test_long_documents_are_windowed_and_merged_by_maximum(self):
        md = self.note(f"---\ntitle: t\n---\n{text_of(150_000)}")
        result, fake, _ = self.build(md, {"product": 0.9, "sales": 0.2}, {"product": 0.3, "sales": 0.8},
                                     {"marketing": 0.76})
        self.assertEqual(len(fake.calls), 3)
        self.assertEqual(result["frontmatter"]["domain-ids"], ["product", "sales", "marketing"])
        self.assertEqual(result["evidence"]["windows"], 3)

    def test_token_budget_overflow_halves_the_window_once(self):
        md = self.note(f"---\ntitle: t\n---\n{text_of(50_000)}")
        result, fake, _ = self.build(md, too_large(), {"product": 0.9}, {"sales": 0.95})
        self.assertEqual(len(fake.calls), 3)
        self.assertEqual(result["frontmatter"]["domain-ids"], ["sales", "product"])
        code, stdout, stderr, _ = self.run_main(md, too_large(), too_large())
        self.assertEqual((code, stdout), (1, ""))
        self.assertEqual(stderr.splitlines()[0], "reason_code=jev_too_large")

    def test_existing_domain_ids_are_preserved_without_a_decision(self):
        md = self.note("---\ndomain-ids: [product, retired-domain]\n---\nBody about other things.\n")
        result, fake, _ = self.build(md, {"3d-art": 0.99})
        self.assertEqual(fake.calls, [])
        self.assertEqual(result["frontmatter"], {"domain-ids": ["product", "retired-domain"],
                                                 "domains": ["Product", "retired-domain"]})
        self.assertEqual(result["evidence"], {"source": "existing", "registry": "ok",
                                              "unknown": ["retired-domain"], "classifier": "domain-extraction:v1"})

        named = self.note("---\ndomain-ids: [product]\ndomains: [Whatever]\n---\nBody.\n", "named.md")
        result, fake, fetched = self.build(named)
        fetched.assert_not_called()
        self.assertEqual(result["frontmatter"], {"domain-ids": ["product"]})

        down = pjregistry.RegistryError("registry_unavailable", "refused")
        result, _, _ = self.build(md, registry=down)
        self.assertEqual(result["frontmatter"], {"domain-ids": ["product", "retired-domain"]})
        self.assertEqual(result["evidence"]["registry"], "unavailable")

    def test_invalid_existing_domain_ids_fail_and_are_preserved(self):
        for value in ("product", "[Product]", "[product, product]", "[1]", "{a: 1}", "[product, '']"):
            with self.subTest(value=value):
                md = self.note(f"---\ndomain-ids: {value}\n---\nBody.\n")
                original = md.read_bytes()
                code, stdout, stderr, fake = self.run_main(md, {"product": 0.99})
                self.assertEqual((code, stdout, fake.calls), (1, "", []))
                self.assertEqual(passes._split_reason(stderr)[0], "invalid_domain_ids")
                self.assertEqual(md.read_bytes(), original)

    def test_no_registered_domains_is_a_skip_not_an_empty_decision(self):
        for registry in ({"schema_version": 1, "projects": {"bb": {"project_id": "bb"}}},          # predates `domains`
                         {"schema_version": 1, "projects": {}, "domains": {}}):
            with self.subTest(registry=registry):
                code, stdout, _, fake = self.run_main(self.note(TRANSCRIPT), {"product": 0.99}, registry=registry)
                self.assertEqual((code, fake.calls), (0, []))
                self.assertEqual(passes._parse_result(stdout),
                                 {"wax_ep_version": 1, "state": "skipped", "reason_code": "no_domains"})

    def test_registry_failure_is_a_failure_never_an_empty_list(self):
        down = pjregistry.RegistryError("registry_unavailable", "http://127.0.0.1:8764/v1/registry: refused")
        code, stdout, stderr, fake = self.run_main(self.note(TRANSCRIPT), {"product": 0.99}, registry=down)
        self.assertEqual((code, stdout, fake.calls), (1, "", []))
        self.assertEqual(stderr.splitlines()[0], "reason_code=registry_unavailable")

    def test_provider_failures_exit_nonzero_with_their_reason(self):
        md = self.note(TRANSCRIPT)
        denied = provider.ProviderError("HTTP 401 from x: key rejected", "provider_auth_rejected", status=401)
        code, stdout, stderr, _ = self.run_main(md, denied)
        self.assertEqual((code, stdout), (1, ""))
        self.assertEqual(stderr.splitlines()[0], "reason_code=provider_auth_rejected")
        self.assertNotIn("blood bank events", stderr)

    def test_empty_document_is_a_skip_not_a_failure(self):
        for text in ("---\ntitle: t\n---\n\n# Transcription: a.ogg\n\n", "", "---\ntitle: t\n---\n"):
            with self.subTest(text=text):
                code, stdout, _, fake = self.run_main(self.note(text))
                self.assertEqual((code, fake.calls), (0, []))
                self.assertEqual(passes._parse_result(stdout),
                                 {"wax_ep_version": 1, "state": "skipped", "reason_code": "empty_document"})

    def test_nothing_accepted_is_a_successful_empty_list_and_the_note_is_untouched(self):
        md = self.note(TRANSCRIPT)
        original = md.read_bytes()
        code, stdout, _, _ = self.run_main(md, {"product": 0.59, "sales": 0.3})
        self.assertEqual(code, 0)
        result = passes._parse_result(stdout)
        self.assertEqual(result["frontmatter"], {"domain-ids": [], "domains": []})
        self.assertEqual(result["evidence"]["probabilities"], {"product": 0.59, "sales": 0.3})
        self.assertEqual(md.read_bytes(), original)

    def test_executable_runs_under_the_pass_interpreter(self):
        env = {**os.environ, "PJ_REGISTRY_URL": f"http://127.0.0.1:{closed_port()}", "PJ_PROJECT_REGISTRY": ""}
        kept = self.note("---\ndomain-ids: [product]\ndomains: [Product]\n---\nBody.\n", "kept.md")
        done = subprocess.run([str(SCRIPT), str(kept), "item-1"], capture_output=True, text=True, env=env, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(passes._parse_result(done.stdout)["frontmatter"], {"domain-ids": ["product"]})

    def test_enabled_in_the_registry_and_ordered_after_projects_in_both_standard_graphs(self):
        import yaml
        doc = yaml.safe_load((COMPONENT_ROOT / "config" / "passes.d" / "domain-extraction.yaml").read_text())
        self.assertEqual((doc["enabled"], doc["auto"], doc["version"], doc["capabilities"]),
                         (True, True, 1, ["document"]))
        self.assertEqual(doc["requires"], [])
        for name in ("transcript-standard", "doc-standard"):
            with self.subTest(pipeline=name):
                graph = yaml.safe_load((COMPONENT_ROOT / "config" / "pipelines.d" / f"{name}.yaml").read_text())
                entry = next(e for e in graph["passes"] if isinstance(e, dict) and e["slug"] == "domain-extraction")
                self.assertEqual(entry["after"], ["project-extraction"])   # ordering only, never a gate
        examples = COMPONENT_ROOT.parents[1] / "components" / "n8n-nodes-heyma" / "examples"
        for release in ("transcript-standard-release.json", "doc-standard-release.json"):
            with self.subTest(release=release):
                nodes = json.loads((examples / release).read_text())["nodes"]
                self.assertIn("n8n-nodes-heyma.wax-pass-domain-extraction", [n["type"] for n in nodes])

    def test_the_key_is_never_a_master_or_anthropic_key_and_matches_a_documented_alias(self):
        self.assertTrue(DE.DEFAULT_KEY_OP.startswith("op://DeLoSecrets/"))
        import yaml
        doc = yaml.safe_load((COMPONENT_ROOT / "config" / "passes.d" / "domain-extraction.yaml").read_text())
        self.assertEqual(doc["env"]["WAX_JEV_API_KEY_OP"], DE.DEFAULT_KEY_OP)


if __name__ == "__main__":
    unittest.main()
