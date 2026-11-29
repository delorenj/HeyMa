"""Drift guards for HeyMa's hub skill (`skills/heyma/`, skillex ADR-0002).

The hub lives beside the code so it can be tested like code. These tests fail
when the skill and the system disagree: a `wax` subcommand the CLI reference
does not mention, a pass the catalog does not list (or lists with the wrong
enabled state), a link that goes nowhere, a file nothing links to, or a nested
`SKILL.md` that a recursive scanner (Hermes rglobs `SKILL.md`) would surface as
a second skill.
"""

import argparse
import contextlib
import io
import importlib.machinery
import importlib.util
from itertools import permutations
import json
import os
import re
import subprocess
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

import yaml
import pytest

from wax import failures

COMPONENT_ROOT = next(parent for parent in Path(__file__).resolve().parents
                      if (parent / "pyproject.toml").is_file())
REPO = COMPONENT_ROOT.parents[1]
SKILLS = REPO / "skills"
HUB = SKILLS / "heyma"
PASSES_D = COMPONENT_ROOT / "config" / "passes.d"

_FENCE = re.compile(r"^(```|~~~).*?^\1", re.S | re.M)
_LINK = re.compile(r"(?<!!)\[[^\]]*\]\(([^)\s]+)(?:\s+\"[^\"]*\")?\)")


def _markdown_files():
    return sorted(p for p in HUB.rglob("*.md") if "__pycache__" not in p.parts)


def _links(md: Path):
    """Relative link targets in a markdown file, code fences excluded."""
    text = _FENCE.sub("", md.read_text())
    for target in _LINK.findall(text):
        if re.match(r"^[a-z][a-z0-9+.-]*:", target, re.I) or target.startswith(("#", "/", "~")):
            continue
        yield target.split("#", 1)[0]


class _Captured(Exception):
    def __init__(self, parser):
        self.parser = parser


def wax_command_tree():
    """Every `wax <cmd> [<sub>]` path, read from the real argparse tree in bin/wax."""
    loader = importlib.machinery.SourceFileLoader("wax_cli_for_hub_test", str(COMPONENT_ROOT / "bin" / "wax"))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)

    def capture(self, *args, **kwargs):
        raise _Captured(self)

    with patch.object(argparse.ArgumentParser, "parse_args", capture), \
            patch.object(argparse.ArgumentParser, "parse_known_args", capture):
        try:
            module.main()
        except _Captured as caught:
            parser = caught.parser
        else:  # pragma: no cover - main() must parse
            raise AssertionError("bin/wax main() never parsed arguments")

    paths = []

    def walk(p, prefix):
        for action in p._actions:
            if isinstance(action, argparse._SubParsersAction):
                for name, child in action.choices.items():
                    paths.append(prefix + (name,))
                    walk(child, prefix + (name,))

    walk(parser, ())
    return paths


from hub_usage_authority import (  # registration-only helpers; no foreign module imports
    _usage_argv, alert_parser_authority, capture_wax_parser, facade_command_paths,
    usage_json, usage_spec_tree, wax_parser_surface,
)


class HubUsageSpecTest(unittest.TestCase):
    """Full parser grammar parity, separately from static-spec byte identity."""

    NATIVE_SPEC = COMPONENT_ROOT / "wax.usage.kdl"
    HUB_SPEC = HUB / "usage.kdl"

    def test_native_spec_matches_parser_and_facade(self):
        self.assertEqual(usage_spec_tree(self.NATIVE_SPEC), wax_parser_surface(),
                         "reconcile native KDL with Wax and downstream alert registration")

    def test_hub_spec_is_byte_identical_to_native_usage_spec_output(self):
        self.assertTrue(self.HUB_SPEC.is_file() and not self.HUB_SPEC.is_symlink(),
                        "skills/heyma/usage.kdl must be a regular file, never a link")
        native = subprocess.run([sys.executable, str(COMPONENT_ROOT / "bin" / "wax"), "--usage-spec"],
                                capture_output=True, check=True).stdout
        self.assertEqual(self.HUB_SPEC.read_bytes(), native,
                         "refresh skills/heyma/usage.kdl from `wax --usage-spec`")

    def test_hub_has_exactly_one_ordered_command_marker_pair(self):
        text = (HUB / "SKILL.md").read_text()
        starts = [m.start() for m in re.finditer(r"<!-- skillex:commands:start -->", text)]
        ends = [m.start() for m in re.finditer(r"<!-- skillex:commands:end -->", text)]
        self.assertEqual(len(starts), 1)
        self.assertEqual(len(ends), 1)
        self.assertLess(starts[0], ends[0])

    def test_generated_index_links_to_operand_grammar(self):
        preamble = (HUB / "SKILL.md").read_text().split("<!-- skillex:commands:start -->")[0]
        self.assertIn("[cli](references/cli.md)", preamble)
        self.assertIn("omits positional operands", preamble)
        self.assertIn("usage.kdl", preamble)


@pytest.mark.parametrize("old,new", [
    ('flag "-n --limit"', 'flag --limit'),
    ('flag "-n --limit"', 'flag "-Z --limit"'),
    ('flag "--verbose -v"', 'flag --verbose'),
    ('flag "-n --limit"', 'flag "-n --limit --invented"'),
    ('flag --label help="Recording label" {\n            arg <LABEL>\n        }',
     'flag --label help="Recording label"'),
    ('    arg <FILE> help="Audio file"\n', ''),
    ('arg <SPLIT_ID> help="Split id"', 'arg "[SPLIT_ID]" required=#false help="Split id"'),
    ('arg <PARTS> var=#true', 'arg <PARTS>'),
    ('arg "[TARGET]" required=#false', 'arg <TARGET>'),
    ('flag --submit var=#true', 'flag --submit'),
    ('flag --run required=#true', 'flag --run'),
    ('choices "stream" "inbox" "both"', 'choices "stream" "inbox" "invented"'),
    ('flag --targets required=#true global=#true', 'flag --targets global=#true'),
    ('flag --projection-cache global=#true', 'flag --invented global=#true'),
    ('flag --state-dir required=#true global=#true', 'flag --state-dir required=#true'),
    ('cmd status help="Inspect offline Alert Mode policy" {}',
     'cmd status help="Inspect offline Alert Mode policy" { flag --invented; }'),
    ('cmd preview help="Explicit field-resolution preview; no live cutover"',
     'cmd invented-preview help="Explicit field-resolution preview; no live cutover"'),
    ('conflicts "--yesterday" "--week"', 'conflicts "--yesterday"'),
    ('conflicts "--yesterday" "--week"', 'conflicts "--week"'),
    ('        conflicts "--week"\n', ''),
    ('conflicts "--yesterday" "--week"', 'conflicts "--yesterday" "--week" "--list"'),
])
def test_native_parity_mutation_negative_controls(tmp_path, old, new):
    """Run the actual parity assertion on valid-KDL reviewer counterexamples."""
    original = HubUsageSpecTest.NATIVE_SPEC.read_text()
    mutated = original.replace(old, new, 1)
    assert original != mutated, old
    spec = tmp_path / "mutation.kdl"
    spec.write_text(mutated)
    _assert_parity_rejects_valid_spec(spec)


def _assert_parity_rejects_valid_spec(spec):
    usage_json(spec)  # real parser must succeed; syntax failure is not our proof
    lint = subprocess.run([*_usage_argv(), "lint", "-W", str(spec)],
                          capture_output=True, text=True, timeout=30,
                          env={**os.environ, "MISE_AUTO_INSTALL": "0"})
    assert lint.returncode == 0, lint.stdout + lint.stderr
    case = HubUsageSpecTest("test_native_spec_matches_parser_and_facade")
    case.NATIVE_SPEC = spec
    with pytest.raises(AssertionError, match="reconcile native KDL"):
        case.test_native_spec_matches_parser_and_facade()


def _usage_explain(spec, argv):
    result = subprocess.run([*_usage_argv(), "explain", "-f", str(spec), "--format", "json",
                             "--", "wax", *argv], capture_output=True, text=True, check=True,
                            timeout=30, env={**os.environ, "MISE_AUTO_INSTALL": "0"})
    # usage explain can exit 0 on invalid input: inspect errors AND refused.
    return json.loads(result.stdout)


@pytest.mark.parametrize("selectors", list(permutations(("--today", "--yesterday", "--week"), 2)))
def test_tx_exclusions_reject_each_pair_in_either_order(selectors):
    argv = ["tx", *selectors]
    with contextlib.redirect_stderr(io.StringIO()), pytest.raises(SystemExit) as exc:
        capture_wax_parser().parse_args(argv)
    assert exc.value.code == 2
    explained = _usage_explain(HubUsageSpecTest.NATIVE_SPEC, argv)
    assert explained["refused"] is None
    assert any("conflicts with" in error for error in explained["errors"]), explained


@pytest.mark.parametrize("selector", [None, "--today", "--yesterday", "--week"])
def test_tx_list_remains_combinable_with_each_selector(selector):
    argv = ["tx", "--list", *([selector] if selector else [])]
    assert capture_wax_parser().parse_args(argv).list is True
    explained = _usage_explain(HubUsageSpecTest.NATIVE_SPEC, argv)
    assert not explained["errors"] and explained["refused"] is None, explained


@pytest.mark.parametrize("command", ["start", "toggle"])
def test_optional_label_value_mutation_is_valid_but_fails_parity(tmp_path, command):
    # Reviewer counterexample: flag.value_optional overrides nested arg.required.
    original = HubUsageSpecTest.NATIVE_SPEC.read_text()
    head, section = original.split(f"    cmd {command} help=", 1)
    old = 'flag --label help="Recording label"'
    assert old in section
    spec = tmp_path / "optional-label.kdl"
    spec.write_text(head + f"    cmd {command} help=" + section.replace(
        old, 'flag --label value_optional=#true help="Recording label"', 1))
    argv = ["rec", command, "--label"]
    with contextlib.redirect_stderr(io.StringIO()), pytest.raises(SystemExit) as exc:
        capture_wax_parser().parse_args(argv)
    assert exc.value.code == 2
    current = _usage_explain(HubUsageSpecTest.NATIVE_SPEC, argv)
    assert current["refused"] and "requires an argument" in current["refused"], current
    changed = _usage_explain(spec, argv)
    assert not changed["errors"] and changed["refused"] is None, changed
    assert usage_spec_tree(spec)[("rec", command)]["flags"][("--label",)][0][0] == (0, 1)
    _assert_parity_rejects_valid_spec(spec)


def test_parser_only_invocation_controls_and_split_default_dispatch():
    parser = capture_wax_parser()
    for alias in ("-n", "--limit"):
        assert parser.parse_args(["tx", alias, "3"]).limit == 3
    assert parser.parse_args(["split", "submit", "fixture-id", "1", "2"]).parts == ["1", "2"]
    assert parser.parse_args(["split", "run"]).target is None
    assert parser.parse_args(["split", "run", "fixture-target", "--submit", "1", "--submit", "2"]).submit == ["1", "2"]
    for argv in (["tx", "-Z", "3"], ["rec", "start", "--label"],
                 ["archive"], ["split", "submit", "fixture-id"], ["vault", "unsweep"]):
        with contextlib.redirect_stderr(io.StringIO()), pytest.raises(SystemExit) as exc:
            parser.parse_args(argv)
        assert exc.value.code == 2
    # Capture the real pre-parse default rewrite; never reach a split handler.
    for argv in (["split"], ["split", "fixture-target"], ["--json", "split", "fixture-target"]):
        captured = capture_wax_parser(argv)
        normalized = captured.captured_argv
        assert normalized[normalized.index("split") + 1] == "run"
        assert captured.parse_args(normalized).sub == "run"


def test_all_facade_spellings_and_downstream_normalization():
    parser, normalize = alert_parser_authority()
    tree = usage_spec_tree(HubUsageSpecTest.NATIVE_SPEC)
    required = ["--targets", "fixture-glob", "--state-dir", "/fixture/state"]
    for prefix in facade_command_paths():
        for action in (["status"], ["enable", "fixture-id"], ["disable", "fixture-id"],
                       ["tone", "fixture-id", "fixture-tone"],
                       ["alias", "add", "fixture-id", "fixture-name"],
                       ["alias", "remove", "fixture-id", "fixture-name"],
                       ["preview", "label", "fixture-handle"]):
            command_path = prefix + tuple(action[:2] if action[0] == "alias" else action[:1])
            assert command_path in tree
            assert tree[command_path]["flags"][("--targets",)][1] is True
            assert tree[command_path]["flags"][("--state-dir",)][1] is True
            # Parse only the extracted registration with the actual source's
            # normalization; no target registry or foreign module is imported.
            for argv in (required + action, action + required + ["--json"]):
                parsed = parser.parse_args(normalize(argv))
                assert parsed.command == action[0]
                assert parsed.targets == "fixture-glob" and parsed.state_dir == "/fixture/state"
    for argv in (["status"], required + ["enable"], required + ["alias", "add", "fixture-id"],
                 required + ["preview", "invented", "fixture-handle"]):
        with contextlib.redirect_stderr(io.StringIO()), pytest.raises(SystemExit) as exc:
            parser.parse_args(normalize(argv))
        assert exc.value.code == 2


class HubShapeTest(unittest.TestCase):
    def test_one_hub_and_no_nested_skill_md(self):
        top = sorted(p.parent.name for p in SKILLS.glob("*/SKILL.md"))
        self.assertEqual(top, ["heyma"], "skills/ holds exactly one hub")
        nested = [str(p.relative_to(HUB)) for p in HUB.rglob("SKILL.md") if p.parent != HUB]
        self.assertEqual(nested, [], "sub-skills are SUBSKILL.md; a nested SKILL.md is auto-listed by Hermes")

    def test_frontmatter(self):
        text = (HUB / "SKILL.md").read_text()
        match = re.match(r"^---\n(.*?)\n---\n", text, re.S)
        self.assertIsNotNone(match, "SKILL.md needs YAML frontmatter")
        meta = yaml.safe_load(match.group(1))
        self.assertEqual(meta["name"], "heyma")
        self.assertLessEqual(len(meta["description"]), 1024)
        # The pre-existing router budget excludes the generated index; its full
        # file still obeys the delivered Skillex 500-line lint budget.
        router = re.sub(r"<!-- skillex:commands:start -->.*?<!-- skillex:commands:end -->",
                        "", text, flags=re.S)
        self.assertLessEqual(len(router.splitlines()), 250, "move router detail to a reference")
        self.assertLessEqual(len(text.splitlines()), 500, "generated hub exceeds Skillex budget")
        for sub in HUB.glob("subskills/*/SUBSKILL.md"):
            sub_meta = yaml.safe_load(re.match(r"^---\n(.*?)\n---\n", sub.read_text(), re.S).group(1))
            self.assertTrue(sub_meta.get("name") and sub_meta.get("description"), sub)

    def test_no_symlinks_or_provenance_receipts(self):
        self.assertEqual([str(p) for p in HUB.rglob("*") if p.is_symlink()], [])
        self.assertEqual([str(p) for p in HUB.rglob(".source.yaml")], [])

    def test_every_relative_link_resolves_inside_the_hub(self):
        hub = HUB.resolve()
        problems = []
        for md in _markdown_files():
            for target in _links(md):
                if not target:
                    continue
                dest = (md.parent / target).resolve()
                if hub not in (dest, *dest.parents):
                    problems.append(f"{md.relative_to(HUB)}: {target} leaves the hub")
                elif not dest.exists():
                    problems.append(f"{md.relative_to(HUB)}: {target} does not exist")
        self.assertEqual(problems, [])

    def test_nothing_is_orphaned(self):
        """Every markdown file is reachable from SKILL.md; every other file is named somewhere."""
        seen, todo = set(), [HUB / "SKILL.md"]
        while todo:
            md = todo.pop().resolve()
            if md in seen:
                continue
            seen.add(md)
            for target in _links(md):
                dest = (md.parent / target).resolve()
                if dest.suffix == ".md" and dest.is_file():
                    todo.append(dest)
        unreachable = [str(p.relative_to(HUB)) for p in _markdown_files() if p.resolve() not in seen]
        self.assertEqual(unreachable, [], "link these from the router or a reference")

        corpus = "\n".join(p.read_text() for p in _markdown_files())
        unnamed = [str(p.relative_to(HUB)) for p in HUB.rglob("*")
                   if p.is_file() and p.suffix != ".md"
                   and "__pycache__" not in p.parts and "tests" not in p.relative_to(HUB).parts
                   and p.name not in corpus]
        self.assertEqual(unnamed, [], "scripts and assets must be named by the doc that uses them")


class HubDriftTest(unittest.TestCase):
    def test_cli_reference_names_every_wax_subcommand(self):
        cli = (HUB / "references" / "cli.md").read_text()
        missing = [" ".join(path) for path in wax_command_tree()
                   if not re.search(r"`wax(?: --json)? " + r"\s+".join(map(re.escape, path)) + r"[` ]", cli)]
        self.assertEqual(missing, [], "add these to skills/heyma/references/cli.md")

    def test_pass_catalog_lists_every_pass_with_its_enabled_state(self):
        catalog = (HUB / "references" / "passes" / "catalog.md").read_text()
        rows = {}
        for line in catalog.splitlines():
            if line.startswith("|"):
                for slug in re.findall(r"`([a-z0-9-]+)`", line.split("|")[1]):
                    rows.setdefault(slug, line)
        problems = []
        for path in sorted(PASSES_D.glob("*.yaml")):
            spec = yaml.safe_load(path.read_text())
            slug, enabled = spec["slug"], bool(spec.get("enabled", False))
            row = rows.get(slug)
            if row is None:
                problems.append(f"{slug}: no row whose first cell names it")
                continue
            cells = [c.strip().lower() for c in row.split("|")[1:-1]]
            states = {c for c in cells if c in {"yes", "no", "enabled", "disabled", "on", "off"}}
            want = {"yes", "enabled", "on"} if enabled else {"no", "disabled", "off"}
            if not states or not states <= want:
                problems.append(f"{slug}: registry enabled={enabled}, catalog row says {sorted(states) or 'nothing'}")
        self.assertEqual(problems, [], "fix skills/heyma/references/passes/catalog.md")

    def test_code_that_names_the_hub_names_a_real_file(self):
        self.assertTrue((REPO / failures.DOCTOR_SKILL).is_file(), failures.DOCTOR_SKILL)


if __name__ == "__main__":
    unittest.main()
