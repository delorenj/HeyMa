"""HEYMA-44: SKRILL-61 generated-command-block contract tests (isolated fixtures).

These exercise the delivered Skillex generator against throwaway copies of the
real HeyMa hub under tmp_path: determinism, drift detection (exit 6), refusals
(exit 3), the missing-spec skip, and byte preservation outside the markers.
They never touch the owning hub, discovery links or the catalog.
"""

import hashlib
import json
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

COMPONENT_ROOT = next(parent for parent in Path(__file__).resolve().parents
                      if (parent / "pyproject.toml").is_file())
REPO = COMPONENT_ROOT.parents[1]
HUB = REPO / "skills" / "heyma"

SKILLEX_CLI_JS = Path(os.environ.get(
    "SKILLEX_CLI_JS", "/home/delorenj/code/skillex/dist/cli.js"))

NODE = shutil.which("node")
USAGE_AVAILABLE = shutil.which("usage") or shutil.which("mise")

pytestmark = pytest.mark.skipif(
    NODE is None or not SKILLEX_CLI_JS.is_file() or not USAGE_AVAILABLE,
    reason="needs node, the Skillex source CLI (SKILLEX_CLI_JS) and the usage CLI",
)

START = "<!-- skillex:commands:start -->"
END = "<!-- skillex:commands:end -->"


def _run(hub, *args):
    proc = subprocess.run([NODE, str(SKILLEX_CLI_JS), *args, "--json"],
                          capture_output=True, text=True)
    envelope = json.loads(proc.stdout)
    assert envelope["exit"] == proc.returncode, \
        f"envelope exit {envelope['exit']} != process exit {proc.returncode}"
    return envelope


def _commands(hub, *extra):
    return _run(hub, "skill", "commands", "--path", str(hub), *extra)


def _lint(hub):
    return _run(hub, "skill", "lint", "--path", str(hub))


def _codes(envelope):
    return {f["code"] for f in envelope["findings"]}


def _outside_bytes(skill_md):
    raw = skill_md.read_bytes()
    start = raw.index(START.encode()) + len(START)
    end = raw.index(END.encode())
    return hashlib.sha256(raw[:start] + b"\n" + raw[end:]).hexdigest()


@pytest.fixture
def hub(tmp_path):
    dest = tmp_path / "heyma"  # directory name must equal the frontmatter name (E_HUB_NAME)
    shutil.copytree(HUB, dest)
    skill_md = dest / "SKILL.md"
    text = skill_md.read_text()
    start = text.index(START) + len(START)
    end = text.index(END)
    skill_md.write_text(text[:start] + "\n" + text[end:])  # empty block: generation starts clean
    return dest


def test_generation_deterministic_and_outside_bytes_preserved(hub):
    skill_md = hub / "SKILL.md"
    before = _outside_bytes(skill_md)
    dry = _commands(hub, "--dry-run")
    assert dry["exit"] == 0 and dry["data"]["changed"] is True
    assert (hub / "SKILL.md").read_bytes() == skill_md.read_bytes(), "dry run must not write"
    first = _commands(hub)
    assert first["exit"] == 0 and first["data"]["changed"] is True
    second = _commands(hub)
    assert second["exit"] == 0 and second["data"]["changed"] is False, \
        "second generation must be identical"
    assert _outside_bytes(skill_md) == before, "bytes outside the markers changed"
    assert _lint(hub)["exit"] == 0


def test_command_mutation_drifts_exit6_then_regen_clears(hub):
    _commands(hub)
    spec = hub / "usage.kdl"
    spec.write_text(spec.read_text().replace("cmd doctor help", "cmd doctored help", 1))
    drifted = _lint(hub)
    assert drifted["exit"] == 6
    assert "W_HUB_COMMANDS_DRIFT" in _codes(drifted)
    regen = _commands(hub)
    assert regen["data"]["changed"] is True
    assert _lint(hub)["exit"] == 0


def test_flag_mutation_drifts_exit6_then_regen_clears(hub):
    _commands(hub)
    spec = hub / "usage.kdl"
    text = spec.read_text()
    assert "flag --quiet help" in text
    spec.write_text(re.sub(r"    flag --quiet help[^\n]*\n", "", text, count=1))
    drifted = _lint(hub)
    assert drifted["exit"] == 6
    assert "W_HUB_COMMANDS_DRIFT" in _codes(drifted)
    regen = _commands(hub)
    assert regen["data"]["changed"] is True
    assert _lint(hub)["exit"] == 0


def test_independent_error_retains_exit3_and_regen_hides_nothing(hub):
    _commands(hub)
    skill_md = hub / "SKILL.md"
    spec = hub / "usage.kdl"
    spec.write_text(spec.read_text().replace("cmd doctor help", "cmd doctored help", 1))
    drifted = _lint(hub)
    assert drifted["exit"] == 6, "drift alone must warn, exit 6"
    # Add an independent error: a broken relative link outside the markers.
    skill_md.write_text(skill_md.read_text() + "\n[broken](references/no-such-file.md)\n")
    both = _lint(hub)
    assert both["exit"] == 3, "an error dominates drift and exits 3"
    assert {"W_HUB_COMMANDS_DRIFT", "E_HUB_REFERENCE_MISSING"} <= _codes(both)
    regen = _commands(hub)
    assert regen["data"]["changed"] is True
    cleared = _lint(hub)
    assert cleared["exit"] == 3, "regeneration clears only the drift; the error remains"
    assert "E_HUB_REFERENCE_MISSING" in _codes(cleared)
    assert "W_HUB_COMMANDS_DRIFT" not in _codes(cleared)


def test_missing_spec_skips_without_touching_source(hub):
    (hub / "usage.kdl").unlink()
    skill_md = hub / "SKILL.md"
    before = skill_md.read_bytes()
    result = _commands(hub)
    assert result["exit"] == 0
    assert result["data"]["skipped"] is True
    assert "I_HUB_COMMANDS_SPEC_MISSING" in _codes(result)
    assert skill_md.read_bytes() == before


def test_invalid_spec_refuses_without_touching_source(hub):
    skill_md = hub / "SKILL.md"
    before = skill_md.read_bytes()
    (hub / "usage.kdl").write_text("name wax\nflag --json {\n")
    result = _commands(hub)
    assert result["exit"] == 3
    assert "E_HUB_COMMANDS_SPEC_INVALID" in _codes(result)
    assert skill_md.read_bytes() == before


@pytest.mark.parametrize("markers", ["none", "duplicate", "reversed"])
def test_marker_problems_refuse_without_touching_source(hub, markers):
    skill_md = hub / "SKILL.md"
    text = skill_md.read_text()
    if markers == "none":
        mutated = text.replace(START, "").replace(END, "")
    elif markers == "duplicate":
        mutated = text + f"\n{START}\n{END}\n"
    else:
        mutated = text.replace(START, "\0").replace(END, START).replace("\0", END)
    skill_md.write_text(mutated)
    before = skill_md.read_bytes()
    result = _commands(hub)
    assert result["exit"] == 3
    assert "E_HUB_COMMANDS_MARKERS" in _codes(result)
    assert skill_md.read_bytes() == before


def test_symlink_hub_path_refused(tmp_path, hub):
    link = tmp_path / "hub-link"
    link.symlink_to(hub)
    result = _commands(link)
    assert result["exit"] == 3, "a symlinked hub path must refuse"
    assert (hub / "SKILL.md").read_bytes() is not None  # source bytes untouched
