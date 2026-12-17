"""JevScorer against a fake Jev transport: no network, no key, no spend."""

import pytest
from langgraph.checkpoint.memory import InMemorySaver

import config
import graph
import jev_scorer
import live
from wax import provider

CANDS = [{"project_id": "gruvato", "name": "Gruvato", "aliases": ["groove auto"], "about": "A music app."},
         {"project_id": "bb", "name": "Bloodbank", "aliases": ["blood bank"], "about": "Event bus."}]


class FakePost:
    def __init__(self, probs, too_large_over=None):
        self.probs, self.too_large_over, self.payloads = probs, too_large_over, []

    def __call__(self, url, payload, *, key, timeout, response_headers=None):
        self.payloads.append(payload)
        if self.too_large_over and len(payload["state"]["transcript"]) > self.too_large_over:
            raise provider.ProviderError("too big", "provider_bad_request", status=400,
                                         detail_code="max_tokens_exceeded")
        text = payload["state"]["transcript"].lower()
        answers = {pid: {"type": "noul", "noul": p(text) if callable(p) else p}
                   for pid, p in self.probs.items()}
        return {"answers": answers, "model": "jev-test", "id": f"req_{len(self.payloads)}",
                "usage": {"input_tokens": 100}}


def test_questions_are_the_live_pass_wording():
    post = FakePost({"gruvato": 0.9, "bb": 0.1})
    jev_scorer.JevScorer(key="k", post=post).score("we shipped groove auto", 0, CANDS)
    sent = post.payloads[0]["questions"]
    assert sent["gruvato"] == live.live_pass().question(CANDS[0])
    assert post.payloads[0]["state"] == {"transcript": "we shipped groove auto"}


def test_hits_carry_jev_probability_and_located_span():
    text = "today on groove auto the mixer works"
    hits = {h.project_id: h for h in
            jev_scorer.JevScorer(key="k", post=FakePost({"gruvato": 0.7, "bb": 0.05})).score(text, 100, CANDS)}
    assert hits["gruvato"].p == 0.7 and hits["gruvato"].rule == "jev+located"
    a, b = hits["gruvato"].span
    assert text[a - 100:b - 100] == "groove auto"
    assert hits["bb"].span is None and hits["bb"].rule == "jev"


def test_too_large_window_is_halved_once_and_best_part_wins():
    text = "x " * 3000 + "blood bank"
    post = FakePost({"gruvato": 0.1, "bb": lambda t: 0.9 if "blood bank" in t else 0.2}, too_large_over=5500)  # halves: 5005 + 3005 chars (2000 overlap)
    scorer = jev_scorer.JevScorer(key="k", post=post)
    hits = {h.project_id: h for h in scorer.score(text, 0, CANDS)}
    assert len(post.payloads) == 3          # 1 refused + 2 halves
    assert hits["bb"].p == 0.9
    assert len(scorer.calls) == 2


def test_cache_means_one_jev_pass_for_baseline_and_graph():
    post = FakePost({"gruvato": 0.6, "bb": 0.05})
    scorer = jev_scorer.CachingScorer(jev_scorer.JevScorer(key="k", post=post))
    case = {"id": "doc", "text": "talked about groove auto pricing"}
    for i in range(3):
        app = graph.build(scorer, checkpointer=InMemorySaver())
        app.invoke(graph.initial_state(case, CANDS, config.LIVE, "jev"), {"configurable": {"thread_id": f"t{i}"}})
    assert len(post.payloads) == 1


def test_jev_routing_sends_near_threshold_to_review():
    post = FakePost({"gruvato": 0.59, "bb": 0.05})   # live pass would reject 0.59; jitter is +-0.06
    app = graph.build(jev_scorer.JevScorer(key="k", post=post), checkpointer=InMemorySaver())
    cfg = {"configurable": {"thread_id": "near"}}
    app.invoke(graph.initial_state({"id": "d", "text": "some talk"}, CANDS, config.LIVE, "jev"), cfg)
    snap = app.get_state(cfg)
    assert snap.next == ("review",)
    item = snap.tasks[0].interrupts[0].value["review"][0]
    assert item["project_id"] == "gruvato" and item["about"] == "A music app."


def test_provider_failure_propagates():
    def boom(*a, **k):
        raise provider.ProviderError("down", "provider_unreachable")
    with pytest.raises(provider.ProviderError):
        jev_scorer.JevScorer(key="k", post=boom).score("t", 0, CANDS)
