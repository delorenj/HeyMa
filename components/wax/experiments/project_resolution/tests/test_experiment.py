"""Guards for the experiment: drift from the live pass, fan-out, and pause/resume across processes."""

import json
import os
import re
import sqlite3
import subprocess
import sys
from pathlib import Path

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.types import Command

import baseline
import config
import fixtures
import graph
from scorer import StubScorer

HERE = Path(__file__).resolve().parents[1]


def test_constants_mirror_the_live_pass():
    src = config.LIVE_PASS.read_text()
    def const(name):
        return float(re.search(rf"^{name} = ([\d_.]+)", src, re.M).group(1).replace("_", ""))
    assert const("DEFAULT_MIN_P") == config.DEFAULT_MIN_P
    assert const("DEFAULT_MIN_P_LONG") == config.DEFAULT_MIN_P_LONG
    assert const("MAX_PROJECTS") == config.MAX_PROJECTS
    assert const("EVIDENCE_MIN_P") == config.EVIDENCE_MIN_P
    assert const("SINGLE_CALL_MAX_CHARS") == config.LIVE.single_call_max_chars
    assert const("WINDOW_CHARS") == config.LIVE.window_chars
    assert const("WINDOW_OVERLAP") == config.LIVE.window_overlap
    assert const("SHORT_DOCUMENT_CHARS") == config.LIVE.short_document_chars


def test_window_spans_match_wax_windows():
    _, case = fixtures.by_id("t07-long-fanout")
    s = config.FIXTURE
    spans = config.window_spans(case["text"], s)
    assert len(spans) > 1
    assert [case["text"][a:b] for a, b in spans] == config.wax_provider.windows(
        case["text"], s.window_chars, s.window_overlap)


def test_fanout_keeps_best_window_per_project():
    candidates, case = fixtures.by_id("t07-long-fanout")
    app = graph.build(checkpointer=InMemorySaver())
    cfg = {"configurable": {"thread_id": "fanout"}}
    out = app.invoke(graph.initial_state(case, candidates, config.FIXTURE), cfg)
    windows = {s["window_id"] for s in out["window_scores"]}
    assert len(windows) == len(out["windows"]) > 1
    assert out["proposal"]["project-ids"] == ["brightwater", "ostrava"]
    for pid, ev in out["proposal"]["evidence"].items():
        a, b = ev["span"]
        assert case["text"][a:b].lower() == pid


def test_existing_ids_short_circuit_without_scoring():
    candidates, case = fixtures.by_id("t08-existing-ids")
    out = graph.build(checkpointer=InMemorySaver()).invoke(
        graph.initial_state(case, candidates, config.FIXTURE), {"configurable": {"thread_id": "keep"}})
    assert out["proposal"] == {"project-ids": ["lanternfish"], "source": "existing",
                               "evidence": {}, "abstained": []}
    assert out["window_scores"] == []


def test_pause_then_resume_on_a_fresh_connection(tmp_path):
    db = tmp_path / "cp.sqlite"
    candidates, case = fixtures.by_id("t05-weak-alias")
    cfg = {"configurable": {"thread_id": graph.thread_id(case["id"], case["text"])}}
    conn = sqlite3.connect(db, check_same_thread=False)
    graph.build(checkpointer=SqliteSaver(conn)).invoke(
        graph.initial_state(case, candidates, config.FIXTURE), cfg)
    conn.close()

    conn = sqlite3.connect(db, check_same_thread=False)   # "new process": new saver, rebuilt graph
    app = graph.build(checkpointer=SqliteSaver(conn))
    assert app.get_state(cfg).next == ("review",)
    app.invoke(Command(resume={"reject": ["pebble-ledger"]}), cfg)
    proposal = app.get_state(cfg).values["proposal"]
    conn.close()
    assert proposal["project-ids"] == [] and proposal["abstained"] == []


def test_cli_exits_at_pause_and_resumes_in_another_process(tmp_path):
    env = {**os.environ, "WAX_PR_DB": str(tmp_path / "cli.sqlite")}
    run = lambda *a: json.loads(subprocess.run([sys.executable, "cli.py", *a], cwd=HERE, env=env,  # noqa: E731
                                               check=True, capture_output=True, text=True).stdout)
    started = run("start", "t02-asr-mangled")
    assert started["status"] == "paused"
    assert started["review"][0]["review"][0]["project_id"] == "quillmark"
    done = run("resume", started["thread_id"], "--accept", "quillmark")
    assert done["status"] == "done"
    assert done["proposal"]["project-ids"] == ["quillmark"]
    assert done["proposal"]["evidence"]["quillmark"]["decided_by"] == "human"


def test_baseline_takes_weak_alias_graph_routes_it_to_review():
    candidates, case = fixtures.by_id("t05-weak-alias")
    b = baseline.decide(case["text"], candidates, StubScorer(), config.FIXTURE)
    assert b["project-ids"] == ["pebble-ledger"]          # the false assignment the graph exists to catch
    app = graph.build(checkpointer=InMemorySaver())
    cfg = {"configurable": {"thread_id": "weak"}}
    app.invoke(graph.initial_state(case, candidates, config.FIXTURE), cfg)
    assert app.get_state(cfg).next == ("review",)


def test_empty_resume_value_does_not_progress():
    """Documents the LangGraph gotcha the CLI/eval guard against: an empty-dict resume re-interrupts."""
    candidates, case = fixtures.by_id("t02-asr-mangled")
    app = graph.build(checkpointer=InMemorySaver())
    cfg = {"configurable": {"thread_id": "falsy"}}
    app.invoke(graph.initial_state(case, candidates, config.FIXTURE), cfg)
    app.invoke(Command(resume={}), cfg)
    assert app.get_state(cfg).next == ("review",)
    app.invoke(Command(resume={"abstain": True}), cfg)
    assert app.get_state(cfg).values["proposal"]["abstained"] == ["quillmark"]
