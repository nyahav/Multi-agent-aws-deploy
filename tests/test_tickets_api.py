"""The /ask and /tickets endpoints on top of the real workflow (AWS clients faked).

Covers the full life of an escalated question: /ask returns a ticket, polling stays
pending until the reviewer submits, then the first poll resumes the paused graph and
returns the reviewer's answer.
"""

import re

import pytest
from fastapi.testclient import TestClient

from app import api as api_module
from app import human_review, main

client = TestClient(api_module.api)
FAQ = "s3://test-bucket/faq_1.txt"
HEX32 = re.compile(r"^[0-9a-f]{32}$")


@pytest.fixture
def served(workflow, monkeypatch):
    """The real API served on the faked workflow, with the domain gate open."""
    monkeypatch.setattr(api_module, "graph_app", workflow.graph)
    monkeypatch.setattr(api_module, "_is_in_domain", lambda question: True)
    return workflow


@pytest.fixture
def deleted_threads(served, monkeypatch):
    """Record checkpoint deletions made by the API."""
    deleted = []
    monkeypatch.setattr(served.graph.checkpointer, "delete_thread", deleted.append)
    return deleted


def _escalate(served, question="something the FAQ does not cover"):
    served.kb.script = [[(0.40, "weak", FAQ)], [(0.45, "weak", FAQ)]]
    return client.post("/ask", json={"question": question})


# --------------------------------------------------------------------------
# /ask
# --------------------------------------------------------------------------

def test_answered_question_returns_answer_and_source(served, deleted_threads):
    served.kb.script = [[(0.90, "faq text", FAQ)]]
    served.llm.answer_text = "Here is the answer."

    response = client.post("/ask", json={"question": "How do I reset my password?"})
    body = response.json()

    assert response.status_code == 200
    assert body["status"] == "answered"
    assert body["answer"] == "Here is the answer."
    assert body["escalated"] is False
    assert body["ticket_id"] is None
    assert body["source"] == FAQ
    assert body["confidence"] == pytest.approx(0.90)
    # Nothing to resume later, so the checkpoint must not be kept.
    assert len(deleted_threads) == 1 and HEX32.match(deleted_threads[0])


def test_escalated_question_returns_a_ticket(served, deleted_threads):
    response = _escalate(served)
    body = response.json()

    assert response.status_code == 200
    assert body["status"] == "pending_human_review"
    assert body["escalated"] is True
    assert HEX32.match(body["ticket_id"])
    assert body["answer"] == main.ESCALATED_MESSAGE
    assert body["source"] is None
    assert served.a2i.calls[0]["HumanLoopName"] == f"ticket-{body['ticket_id']}"
    # The paused graph must stay resumable, so its checkpoint must be kept.
    assert deleted_threads == []


def test_failed_escalation_returns_no_ticket(served, deleted_threads):
    served.a2i.error = RuntimeError("a2i unavailable")

    body = _escalate(served).json()

    assert body["status"] == "escalation_failed"
    assert body["escalated"] is False
    assert body["ticket_id"] is None
    assert body["answer"] == main.ESCALATION_FAILED_MESSAGE
    assert len(deleted_threads) == 1  # nothing is waiting, so nothing to keep


# --------------------------------------------------------------------------
# /tickets/{id}
# --------------------------------------------------------------------------

def test_ticket_stays_pending_until_the_reviewer_submits(served, monkeypatch):
    ticket = _escalate(served).json()["ticket_id"]
    monkeypatch.setattr(human_review, "fetch_completed_answer", lambda loop: (human_review.PENDING, None))

    response = client.get(f"/tickets/{ticket}")

    assert response.status_code == 200
    assert response.json() == {"ticket_id": ticket, "status": "pending_human_review", "answer": None}


def test_first_poll_after_review_resumes_the_graph_and_returns_the_answer(served, monkeypatch):
    ticket = _escalate(served).json()["ticket_id"]
    lookups = []

    def completed(loop_name):
        lookups.append(loop_name)
        return human_review.COMPLETED, "Call the branch on Sunday."

    monkeypatch.setattr(human_review, "fetch_completed_answer", completed)

    response = client.get(f"/tickets/{ticket}")

    assert response.status_code == 200
    assert response.json() == {"ticket_id": ticket, "status": "answered", "answer": "Call the branch on Sunday."}
    assert lookups == [f"ticket-{ticket}"]
    assert len(served.a2i.calls) == 1  # resuming must not open a second review

    # Once resumed, the answer comes from the checkpoint: no further A2I/S3 lookups.
    def must_not_be_called(loop_name):
        raise AssertionError("A2I was queried for a ticket that is already answered")

    monkeypatch.setattr(human_review, "fetch_completed_answer", must_not_be_called)
    again = client.get(f"/tickets/{ticket}")
    assert again.json()["answer"] == "Call the branch on Sunday."


def test_failed_review_is_reported(served, monkeypatch):
    ticket = _escalate(served).json()["ticket_id"]
    monkeypatch.setattr(human_review, "fetch_completed_answer", lambda loop: (human_review.FAILED, None))

    body = client.get(f"/tickets/{ticket}").json()

    assert body["status"] == "failed"
    assert "support team" in body["answer"]


def test_lookup_error_is_a_retryable_503_and_does_not_resume(served, monkeypatch):
    ticket = _escalate(served).json()["ticket_id"]
    monkeypatch.setattr(human_review, "fetch_completed_answer", lambda loop: (human_review.ERROR, None))

    assert client.get(f"/tickets/{ticket}").status_code == 503

    # Still paused: a later successful poll can resume it.
    snapshot = served.graph.get_state(served.config(ticket))
    assert snapshot.next == ("await_human_review",)


def test_malformed_ticket_id_is_a_404(served):
    assert client.get("/tickets/not-a-ticket").status_code == 404
    assert client.get("/tickets/" + "A" * 32).status_code == 404  # uppercase is not a valid id


def test_unknown_ticket_is_a_404(served):
    assert client.get("/tickets/" + "b" * 32).status_code == 404


# --------------------------------------------------------------------------
# Metrics labelling
# --------------------------------------------------------------------------

def test_metrics_label_routes_by_template_not_raw_url(served):
    ticket_like = "c" * 32
    client.get(f"/tickets/{ticket_like}")

    body = client.get("/metrics").text

    assert 'path="/tickets/{ticket_id}"' in body
    assert ticket_like not in body, "raw ticket ids must not become metric labels"
