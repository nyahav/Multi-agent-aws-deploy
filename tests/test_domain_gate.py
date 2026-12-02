"""
test_domain_gate.py
===================
The domain gate in front of /ask must fail closed: an out-of-domain question is
refused, and a classifier that errors or gives an unusable answer must not let
the question through to retrieval or generation.

These tests replace the Bedrock classifier and the LangGraph workflow, so they
run offline.
"""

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
    def __init__(self):
        self.calls = []

    def invoke(self, state):
        self.calls.append(state)
        return {"final_answer": "graph answer", "confidence": 0.9}


def _post(question="How do I reset my password?"):
    return client.post("/ask", json={"question": question})


def test_off_topic_verdict_is_refused_and_graph_is_not_run(monkeypatch):
    monkeypatch.setattr(api_module, "_bedrock", FakeClassifier(verdict="NO"))
    graph = FakeGraph()
    monkeypatch.setattr(api_module, "graph_app", graph)

    response = _post("Who won the football match?")

    assert response.status_code == 200
    assert response.json() == {"answer": OFF_TOPIC_MSG, "confidence": 0.0, "escalated": False}
    assert graph.calls == []


def test_in_domain_verdict_runs_the_graph(monkeypatch):
    monkeypatch.setattr(api_module, "_bedrock", FakeClassifier(verdict="YES"))
    graph = FakeGraph()
    monkeypatch.setattr(api_module, "graph_app", graph)

    response = _post()

    assert response.status_code == 200
    assert response.json()["answer"] == "graph answer"
    assert len(graph.calls) == 1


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
