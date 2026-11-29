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

from hub_usage_authority import _usage_argv

COMPONENT_ROOT = next(parent for parent in Path(__file__).resolve().parents
                      if (parent / "pyproject.toml").is_file())
REPO = COMPONENT_ROOT.parents[1]
HUB = REPO / "skills" / "heyma"

SKILLEX_CLI_JS = Path(os.environ.get(
    "SKILLEX_CLI_JS", str(Path.home() / "code/skillex/dist/cli.js")))
NODE = shutil.which("node")

START = "<!-- skillex:commands:start -->"
END = "<!-- skillex:commands:end -->"


@pytest.fixture(autouse=True)
def _require_delivered_tools():
    if NODE is None or not SKILLEX_CLI_JS.is_file():
        pytest.skip("needs node and delivered Skillex source CLI (SKILLEX_CLI_JS)")
    _usage_argv()  # actually probe PATH/mise; never install


def _run(hub, *args):
    proc = subprocess.run([NODE, str(SKILLEX_CLI_JS), *args, "--json"],
                          env={**os.environ, "MISE_AUTO_INSTALL": "0"},
                          capture_output=True, text=True, timeout=45)
    assert proc.stdout, f"Skillex emitted no envelope: {proc.stderr}"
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
    before_bytes = skill_md.read_bytes()
    spec_before = (hub / "usage.kdl").read_bytes()
    dry = _commands(hub, "--dry-run")
    assert dry["exit"] == 0 and dry["data"]["changed"] is True
    assert skill_md.read_bytes() == before_bytes, "dry run must not write"
    assert (hub / "usage.kdl").read_bytes() == spec_before, "dry run changed spec bytes"
    first = _commands(hub)
    assert first["exit"] == 0 and first["data"]["changed"] is True
    first_bytes = skill_md.read_bytes()
    second = _commands(hub)
    assert second["exit"] == 0 and second["data"]["changed"] is False, \
        "second generation must be identical"
    assert skill_md.read_bytes() == first_bytes, "second generation changed full bytes"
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
    before = {name: (hub / name).read_bytes() for name in ("SKILL.md", "usage.kdl")}
    result = _commands(link)
    assert result["exit"] == 3, "a symlinked hub path must refuse"
    assert "E_HUB_COMMANDS_IO" in _codes(result)
    assert {name: (hub / name).read_bytes() for name in before} == before, "refusal changed source bytes"


@pytest.mark.parametrize("name,code", [
    ("usage.kdl", "E_HUB_COMMANDS_SPEC_INVALID"),
    ("SKILL.md", "E_HUB_COMMANDS_MARKERS"),
])
def test_symlink_file_refused_without_touching_backing_bytes(tmp_path, hub, name, code):
    path = hub / name
    backing = tmp_path / (name + ".backing")
    path.rename(backing)
    path.symlink_to(backing)
    before = {n: (hub / n).read_bytes() for n in ("SKILL.md", "usage.kdl")}
    result = _commands(hub)
    assert result["exit"] == 3 and code in _codes(result)
    assert {n: (hub / n).read_bytes() for n in before} == before
    assert backing.read_bytes() == before[name]
    assert path.is_symlink()


def test_ancestor_symlink_refused_without_touching_source(tmp_path, hub):
    parent = tmp_path / "ancestor-link"
    parent.symlink_to(tmp_path, target_is_directory=True)
    before = {n: (hub / n).read_bytes() for n in ("SKILL.md", "usage.kdl")}
    result = _commands(parent / hub.name)
    assert result["exit"] == 3 and "E_HUB_COMMANDS_IO" in _codes(result)
    assert {n: (hub / n).read_bytes() for n in before} == before


def test_nonregular_spec_refuses_without_permissions_change(hub):
    # Deterministic non-readable-as-file branch; does NOT claim to exercise EACCES.
    spec = hub / "usage.kdl"
    spec.unlink()
    spec.mkdir()
    sentinel = spec / "preserved"
    sentinel.write_bytes(b"nonregular fixture; no chmod")
    before = (hub / "SKILL.md").read_bytes()
    result = _commands(hub)
    assert result["exit"] == 3 and "E_HUB_COMMANDS_SPEC_INVALID" in _codes(result)
    assert (hub / "SKILL.md").read_bytes() == before
    assert spec.is_dir() and sentinel.read_bytes() == b"nonregular fixture; no chmod"


def test_checked_in_hub_is_fresh_without_regeneration():
    # Deliberately use the real checked-in block, not the emptied hub fixture.
    before = {n: (HUB / n).read_bytes() for n in ("SKILL.md", "usage.kdl")}
    lint = _lint(HUB)
    assert "W_HUB_COMMANDS_DRIFT" not in _codes(lint), lint
    assert lint["exit"] == 0, lint  # report unrelated findings; never hide them
    dry = _commands(HUB, "--dry-run")
    assert dry["exit"] == 0 and dry["data"] == {
        "path": str(HUB / "SKILL.md"), "changed": False, "skipped": False}, dry
    assert {n: (HUB / n).read_bytes() for n in before} == before


def test_stale_source_negative_control_is_detected(tmp_path, monkeypatch):
    source = tmp_path / "heyma"
    shutil.copytree(HUB, source)
    md = source / "SKILL.md"
    original = md.read_text()
    mutated = original.replace("- `wax doctor`", "- `wax stale-doctor`", 1)
    assert original != mutated
    md.write_text(mutated)
    monkeypatch.setitem(globals(), "HUB", source)
    with pytest.raises(AssertionError, match="W_HUB_COMMANDS_DRIFT"):
        test_checked_in_hub_is_fresh_without_regeneration()


@pytest.mark.parametrize("mode", ["dry-run", "symlink-refusal"])
def test_partial_write_negative_controls(tmp_path, hub, monkeypatch, mode):
    # Real CLI first, then an intentional fixture-only fault with its real result
    # unchanged. The production safety assertions must fail on partial writes.
    real_commands = _commands

    def corrupt_after_real(target, *extra):
        result = real_commands(target, *extra)
        if "--dry-run" in extra or target.is_symlink():
            md = target / "SKILL.md"
            md.write_bytes(md.read_bytes().replace(END.encode(), b"FAULT: partial write\n" + END.encode(), 1))
        return result

    monkeypatch.setitem(globals(), "_commands", corrupt_after_real)
    with pytest.raises(AssertionError, match="dry run must not write|refusal changed source bytes"):
        if mode == "dry-run":
            test_generation_deterministic_and_outside_bytes_preserved(hub)
        else:
            test_symlink_hub_path_refused(tmp_path, hub)
