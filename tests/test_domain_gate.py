"""
test_domain_gate.py
===================
The domain gate in front of /ask must fail closed: an out-of-domain question is
refused, and a classifier that errors or gives an unusable answer must not let
the question through to retrieval or generation.

These tests replace the Bedrock classifier and the LangGraph workflow, so they
run offline.
"""

from types import SimpleNamespace

from fastapi.testclient import TestClient

from app import api as api_module
from app.api import OFF_TOPIC_MSG, api

client = TestClient(api)


class FakeClassifier:
    """Stands in for the Bedrock runtime client used by the domain gate."""

    def __init__(self, verdict=None, error=None):
        self.verdict = verdict
        self.error = error
        self.calls = 0

    def converse(self, **kwargs):
        self.calls += 1
        if self.error is not None:
            raise self.error
        return {"output": {"message": {"content": [{"text": self.verdict}]}}}


class FakeGraph:
    """Minimal stand-in for the compiled graph: records invocations, returns a fixed state."""

    def __init__(self):
        self.calls = []

    def invoke(self, state, config=None):
        self.calls.append(state)

    def get_state(self, config):
        values = {"final_answer": "graph answer", "confidence": 0.9, "outcome": "answered"}
        return SimpleNamespace(values=values, next=())


def _post(question="How do I reset my password?"):
    return client.post("/ask", json={"question": question})


def test_off_topic_verdict_is_refused_and_graph_is_not_run(monkeypatch):
    monkeypatch.setattr(api_module, "_bedrock", FakeClassifier(verdict="NO"))
    graph = FakeGraph()
    monkeypatch.setattr(api_module, "graph_app", graph)

    response = _post("Who won the football match?")

    assert response.status_code == 200
    body = response.json()
    assert body["answer"] == OFF_TOPIC_MSG
    assert body["confidence"] == 0.0
    assert body["escalated"] is False
    assert body["status"] == "off_topic"
    assert body["ticket_id"] is None
    assert graph.calls == []


def test_in_domain_verdict_runs_the_graph(monkeypatch):
    monkeypatch.setattr(api_module, "_bedrock", FakeClassifier(verdict="YES"))
    graph = FakeGraph()
    monkeypatch.setattr(api_module, "graph_app", graph)

    response = _post()

    assert response.status_code == 200
    assert response.json()["answer"] == "graph answer"
    assert len(graph.calls) == 1
    assert graph.calls[0]["question"] == "How do I reset my password?"


def test_classifier_error_fails_closed_with_503(monkeypatch):
    monkeypatch.setattr(api_module, "_bedrock", FakeClassifier(error=RuntimeError("throttled")))
    graph = FakeGraph()
    monkeypatch.setattr(api_module, "graph_app", graph)

    response = _post()

    assert response.status_code == 503
    assert graph.calls == [], "an unchecked question must never reach the workflow"


def test_unexpected_verdict_fails_closed_with_503(monkeypatch):
    monkeypatch.setattr(api_module, "_bedrock", FakeClassifier(verdict="Sure, this is about investing"))
    graph = FakeGraph()
    monkeypatch.setattr(api_module, "graph_app", graph)

    response = _post()

    assert response.status_code == 503
    assert graph.calls == []


def test_verdict_is_parsed_case_and_punctuation_insensitively(monkeypatch):
    monkeypatch.setattr(api_module, "_bedrock", FakeClassifier(verdict=" yes. "))
    monkeypatch.setattr(api_module, "graph_app", FakeGraph())
    assert _post().status_code == 200


def test_blank_and_oversized_questions_are_rejected_before_the_classifier(monkeypatch):
    classifier = FakeClassifier(verdict="YES")
    monkeypatch.setattr(api_module, "_bedrock", classifier)
    monkeypatch.setattr(api_module, "graph_app", FakeGraph())

    assert _post("   ").status_code == 422  # whitespace only
    assert _post("").status_code == 422
    assert _post("x" * 1001).status_code == 422
    assert classifier.calls == 0
