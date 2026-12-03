"""Executable identity: a pass's prompt lives in its executable, so the executable's content
hash (`command_sha256`) is part of the pass definition and so of every `definition_id`.

The other half is safety: a plan minted before the hash existed keeps the definition it was
frozen with, so nothing that already completed re-runs, finalize still matches, and replan
does not treat the missing hash as a change to a settled pass.
"""

import hashlib
import importlib.util
import json
from importlib.machinery import SourceFileLoader
from pathlib import Path
from unittest.mock import patch

import yaml

from wax import component, finalize, ledger, operations, passes, pipelines

from passes_chain_test import ChainCase  # noqa: E402  (a fixture base; it has no tests of its own)

COMPONENT = Path(__file__).resolve().parents[1]
STARTED = "bloodbank.evt.audio.task.started"


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _edit(script: Path, line: str = "# prompt: be more concise") -> None:
    script.write_text(script.read_text() + line + "\n")


class RegistryHashTest(ChainCase):
    def test_the_registry_hashes_the_executable_the_command_names(self):
        self.add_pass("titled", {})
        self.assertEqual(passes.registry()["titled"]["command_sha256"], _sha(self.registry_dir / "titled.sh"))

    def test_component_root_resolves_like_the_runner(self):
        script = self.root / "config" / "passes.d" / "bin" / "titled"
        script.parent.mkdir(parents=True)
        script.write_text("#!/bin/sh\necho '{\"wax_ep_version\": 1}'\n")
        self.write_yaml("titled", yaml.safe_dump({
            "slug": "titled", "enabled": True,
            "command": ["{component_root}/config/passes.d/bin/titled", "{md_path}"]}))
        with patch.object(component, "ROOT", self.root):
            self.assertEqual(passes.registry()["titled"]["command_sha256"], _sha(script))

    def test_a_bare_program_or_a_missing_file_has_no_hash_and_never_fails(self):
        self.write_yaml("onpath", yaml.safe_dump({"slug": "onpath", "enabled": True,
                                                  "command": ["python3", "-c", "pass"]}))
        self.write_yaml("gone", yaml.safe_dump({"slug": "gone", "enabled": True,
                                                "command": [str(self.root / "nope"), "{md_path}"]}))
        # Computed, never authored: a YAML cannot vouch for bytes it does not hold.
        self.write_yaml("authored", yaml.safe_dump({"slug": "authored", "enabled": True,
                                                    "command_sha256": "f" * 64, "command": ["sh"]}))
        registry = passes.registry()
        for slug in ("onpath", "gone", "authored"):
            self.assertNotIn("command_sha256", registry[slug], slug)

    def test_an_executable_edit_is_a_new_definition(self):
        self.add_pass("titled", {})
        before = operations.definition_id(passes.registry()["titled"])
        _edit(self.registry_dir / "titled.sh")
        self.assertNotEqual(operations.definition_id(passes.registry()["titled"]), before)

    def test_ep_list_shows_the_hash(self):
        self.add_pass("titled", {})
        loader = SourceFileLoader("wax_cli_command_hash", str(COMPONENT / "bin" / "wax"))
        spec = importlib.util.spec_from_loader(loader.name, loader)
        cli = importlib.util.module_from_spec(spec)
        loader.exec_module(cli)
        row = next(r for r in cli.ep_list_rows() if r["slug"] == "titled")
        self.assertEqual(row["command_sha256"], _sha(self.registry_dir / "titled.sh"))


class FrozenPlanTest(ChainCase):
    def legacy_plan(self) -> dict:
        """The plan a pre-hash waxd minted: today's definitions without command_sha256."""
        passes.ensure_plan(self.item)
        row = ledger.connect().execute("SELECT definitions FROM processing_plans WHERE item_id=?",
                                       (self.item,)).fetchone()
        plan = json.loads(row["definitions"])
        for ep in plan.values():
            ep.pop("command_sha256", None)
        ledger.connect().execute("UPDATE processing_plans SET definitions=? WHERE item_id=?",
                                 (json.dumps(plan, sort_keys=True), self.item))
        return plan

    def stored_plan(self) -> dict:
        row = ledger.connect().execute("SELECT definitions FROM processing_plans WHERE item_id=?",
                                       (self.item,)).fetchone()
        return json.loads(row["definitions"])

    def test_a_pre_hash_plan_never_reruns_a_completed_pass(self):
        self.add_pass("done", {"frontmatter": {"summary": "A grounded summary."}})
        plan = self.legacy_plan()
        self.assertEqual([r["state"] for r in passes.run_auto(self.item)], ["completed"])
        self.assertEqual(self.pass_row("done")["definition_id"], operations.definition_id(plan["done"]))
        # The live registry now hashes the executable, and the executable moves on: no storm.
        _edit(self.registry_dir / "done.sh")
        self.assertIn("command_sha256", passes.registry()["done"])
        again = passes.run_auto(self.item)
        self.assertEqual(again[0].get("skipped"), "already completed at this version")
        self.assertEqual(self.pass_row("done")["attempt"], 1)
        self.assertTrue(finalize.finalize(self.item)["finalized"])

    def test_a_new_plan_freezes_the_hash_and_the_ledger_records_it(self):
        self.add_pass("done", {})
        plan = passes.ensure_plan(self.item)
        self.assertEqual(plan["done"]["command_sha256"], _sha(self.registry_dir / "done.sh"))
        passes.run_auto(self.item)
        self.assertEqual(self.pass_row("done")["definition_id"], operations.definition_id(plan["done"]))
        self.assertTrue(finalize.finalize(self.item)["finalized"])

    def test_task_started_carries_the_hash_that_actually_ran(self):
        self.add_pass("done", {})
        plan = passes.ensure_plan(self.item)
        script = self.registry_dir / "done.sh"
        _edit(script, "# edited after the plan froze")
        with self.assertLogs("wax.passes", level="WARNING") as logs:
            self.assertEqual(passes.run_auto(self.item)[0]["state"], "completed")
        self.assertIn("changed since this definition was frozen", "\n".join(logs.output))
        started = [envelope for _, _, envelope in self.outbox(STARTED)]
        self.assertEqual(started[-1]["data"]["command_sha256"], _sha(script))
        # The ledger keeps the plan's definition, which is what finalize matches on.
        self.assertEqual(self.pass_row("done")["definition_id"], operations.definition_id(plan["done"]))
        self.assertTrue(finalize.finalize(self.item)["finalized"])

    def test_replan_of_a_pre_hash_plan_moves_only_the_unfinished_pass(self):
        self.add_pass("done", {"frontmatter": {"summary": "A grounded summary."}})
        self.add_pass("stuck", fails=True)
        self.legacy_plan()
        states = {r["ep_slug"]: r["state"] for r in passes.run_auto(self.item)}
        self.assertEqual(states, {"done": "completed", "stuck": "failed"})
        self.add_pass("stuck", {})  # the fix lands in the executable
        dry = passes.replan(self.item)
        self.assertEqual(dry["changed"], {"stuck": {"fields": ["command_sha256"]}})
        self.assertTrue(passes.replan(self.item, apply=True)["applied"])
        stored = self.stored_plan()
        self.assertNotIn("command_sha256", stored["done"], "a settled pass keeps the definition it ran under")
        self.assertEqual(stored["stuck"]["command_sha256"], _sha(self.registry_dir / "stuck.sh"))
        self.assertEqual({r["ep_slug"]: r["state"] for r in passes.run_auto(self.item)},
                         {"done": "completed", "stuck": "completed"})
        self.assertEqual(self.pass_row("done")["attempt"], 1)
        self.assertTrue(finalize.finalize(self.item)["finalized"])

    def test_replan_still_refuses_a_real_change_to_a_settled_pass(self):
        self.add_pass("done", {"frontmatter": {"summary": "A grounded summary."}})
        self.add_pass("stuck", fails=True)
        self.legacy_plan()
        passes.run_auto(self.item)
        self.add_pass("done", {"frontmatter": {"summary": "A grounded summary."}}, env={"X": "changed"})
        with self.assertRaises(passes.PassError) as caught:
            passes.replan(self.item, apply=True)
        self.assertIn("already finished", str(caught.exception))


class CompiledDriftTest(ChainCase):
    def test_compiled_nodes_drift_on_a_missing_or_moved_hash(self):
        self.add_pass("done", {})
        registry = passes.registry()
        compiled = pipelines._validate("graph", {"name": "graph", "trigger": "manual", "passes": ["done"]},
                                       registry)
        self.assertEqual(compiled["passes"][0]["registry"]["command_sha256"], _sha(self.registry_dir / "done.sh"))
        self.assertEqual(pipelines.registry_drift(compiled, registry)["count"], 0)
        # A pipeline compiled before hashing reports drift until it is recompiled.
        legacy = json.loads(json.dumps(compiled))
        legacy["passes"][0]["registry"].pop("command_sha256")
        self.assertEqual(pipelines.registry_drift(legacy, registry)["count"], 1)
        # An executable edit is registry movement the frozen graph has not adopted.
        _edit(self.registry_dir / "done.sh")
        self.assertEqual(pipelines.registry_drift(compiled, passes.registry())["changed"][0]["slug"], "done")


if __name__ == "__main__":
    import unittest
    unittest.main()
