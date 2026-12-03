"""The S3 human-review backend and the reviewer endpoints (AWS clients faked).

This is the default review path now that Amazon A2I is closed to new customers: an
escalation writes a pending record, a reviewer answers over the API, and the next
poll of the ticket resumes the paused workflow with that answer.
"""

import json
from types import SimpleNamespace

import pytest
from botocore.exceptions import ClientError
from fastapi.testclient import TestClient

from app import api as api_module
from app import config, human_review, main

client = TestClient(api_module.api)
FAQ = "s3://test-bucket/faq_1.txt"
TOKEN = "reviewer-secret"
HEADERS = {"X-Reviewer-Token": TOKEN}
BUCKET = "feedback-test"


class FakeS3:
    def __init__(self):
        self.objects = {}
        self.put_error = None

    def put_object(self, Bucket, Key, Body, **kwargs):
        if self.put_error is not None:
            raise self.put_error
        assert Bucket == BUCKET
        self.objects[Key] = Body

    def get_object(self, Bucket, Key):
        assert Bucket == BUCKET
        if Key not in self.objects:
            raise ClientError({"Error": {"Code": "NoSuchKey", "Message": "missing"}}, "GetObject")
        body = self.objects[Key]
        return {"Body": SimpleNamespace(read=lambda: body)}

    def list_objects_v2(self, Bucket, Prefix, MaxKeys):
        keys = sorted(k for k in self.objects if k.startswith(Prefix))[:MaxKeys]
        return {"Contents": [{"Key": k} for k in keys]}


class FakeLambda:
    def __init__(self):
        self.calls = []
        self.error = None

    def invoke(self, **kwargs):
        if self.error is not None:
            raise self.error
        self.calls.append(kwargs)
        return {"StatusCode": 202}


@pytest.fixture
def reviews(workflow, monkeypatch):
    """The API on the faked workflow, using the s3 review backend and a fake bucket."""
    fake_settings = SimpleNamespace(
        **{**vars(config.settings), "feedback_bucket": BUCKET, "reviewer_token": TOKEN, "review_lambda_name": "feedback-fn"}
    )
    env = SimpleNamespace(workflow=workflow, s3=FakeS3(), lam=FakeLambda(), settings=fake_settings)
    monkeypatch.setattr(human_review, "REVIEW_BACKEND", "s3")
    monkeypatch.setattr(human_review, "_s3", env.s3)
    monkeypatch.setattr(human_review, "_lambda", env.lam)
    monkeypatch.setattr(human_review, "settings", fake_settings)
    monkeypatch.setattr(api_module, "settings", fake_settings)
    monkeypatch.setattr(api_module, "graph_app", workflow.graph)
    monkeypatch.setattr(api_module, "_is_in_domain", lambda question: True)
    monkeypatch.setattr(workflow.graph.checkpointer, "delete_thread", lambda thread: None)
    return env


def _escalate(reviews, question="something the FAQ does not cover", sentiment="NEUTRAL"):
    reviews.workflow.comprehend.sentiment = sentiment
    reviews.workflow.kb.script = [[(0.40, "weak faq text", FAQ)], [(0.45, "weak faq text", FAQ)]]
    body = client.post("/ask", json={"question": question}).json()
    assert body["status"] == "pending_human_review"
    return body["ticket_id"]


def test_escalation_writes_a_pending_record_and_does_not_call_a2i(reviews):
    ticket = _escalate(reviews, "How do I give someone power of attorney?")

    record = json.loads(reviews.s3.objects[f"reviews/pending/ticket-{ticket}.json"])
    assert record["loopName"] == f"ticket-{ticket}"
    assert record["inputContent"]["question"] == "How do I give someone power of attorney?"
    assert record["inputContent"]["faq_suggestion"] == "weak faq text"
    assert reviews.workflow.a2i.calls == []


def test_escalation_fails_cleanly_when_the_record_cannot_be_written(reviews):
    reviews.s3.put_error = ClientError({"Error": {"Code": "AccessDenied", "Message": "no"}}, "PutObject")
    reviews.workflow.kb.script = [[(0.40, "weak", FAQ)], [(0.45, "weak", FAQ)]]

    body = client.post("/ask", json={"question": "something the FAQ does not cover"}).json()

    assert body["status"] == "escalation_failed"
    assert body["ticket_id"] is None


def test_ticket_stays_pending_until_a_reviewer_answers(reviews):
    ticket = _escalate(reviews)

    body = client.get(f"/tickets/{ticket}").json()

    assert body["status"] == "pending_human_review"
    assert body["answer"] is None


def test_full_round_trip_resumes_the_ticket_and_updates_the_knowledge_base(reviews):
    ticket = _escalate(reviews, "Can I donate shares to a charity?")

    response = client.post(f"/tickets/{ticket}/answer", json={"answer": "Yes, contact support."}, headers=HEADERS)

    assert response.status_code == 200
    assert response.json() == {"ticket_id": ticket, "status": "review_submitted", "kb_update_triggered": True}

    # The stored answer has the same shape A2I writes, so the feedback Lambda reads it unchanged.
    stored = json.loads(reviews.s3.objects[f"reviews/answers/ticket-{ticket}.json"])
    assert stored["humanAnswers"][0]["answerContent"]["human_response"] == "Yes, contact support."
    assert stored["inputContent"]["question"] == "Can I donate shares to a charity?"

    (call,) = reviews.lam.calls
    assert call["FunctionName"] == "feedback-fn"
    assert call["InvocationType"] == "Event"
    detail = json.loads(call["Payload"])["detail"]
    assert detail["humanLoopName"] == f"ticket-{ticket}"
    assert detail["humanLoopOutput"]["outputS3Uri"] == f"s3://{BUCKET}/reviews/answers/ticket-{ticket}.json"

    resumed = client.get(f"/tickets/{ticket}").json()
    assert resumed == {"ticket_id": ticket, "status": "answered", "answer": "Yes, contact support."}
    assert len(reviews.lam.calls) == 1  # resuming must not trigger a second KB update


def test_answer_is_kept_when_the_lambda_cannot_be_invoked(reviews):
    ticket = _escalate(reviews)
    reviews.lam.error = RuntimeError("lambda unavailable")

    response = client.post(f"/tickets/{ticket}/answer", json={"answer": "Call us."}, headers=HEADERS)

    assert response.status_code == 200
    assert response.json()["kb_update_triggered"] is False
    assert client.get(f"/tickets/{ticket}").json()["answer"] == "Call us."


def test_second_answer_is_rejected(reviews):
    ticket = _escalate(reviews)
    client.post(f"/tickets/{ticket}/answer", json={"answer": "First."}, headers=HEADERS)

    response = client.post(f"/tickets/{ticket}/answer", json={"answer": "Second."}, headers=HEADERS)

    assert response.status_code == 409
    assert client.get(f"/tickets/{ticket}").json()["answer"] == "First."


def test_answering_after_the_ticket_resumed_is_rejected(reviews):
    ticket = _escalate(reviews)
    client.post(f"/tickets/{ticket}/answer", json={"answer": "Done."}, headers=HEADERS)
    client.get(f"/tickets/{ticket}")  # resumes and finishes the workflow

    response = client.post(f"/tickets/{ticket}/answer", json={"answer": "Again."}, headers=HEADERS)

    assert response.status_code == 409


@pytest.mark.parametrize("ticket", ["f" * 32, "not-a-ticket", "../etc/passwd"])
def test_unknown_or_malformed_ticket_is_404(reviews, ticket):
    response = client.post(f"/tickets/{ticket}/answer", json={"answer": "x"}, headers=HEADERS)

    assert response.status_code == 404


def test_blank_answer_is_rejected(reviews):
    ticket = _escalate(reviews)

    response = client.post(f"/tickets/{ticket}/answer", json={"answer": ""}, headers=HEADERS)

    assert response.status_code == 422


@pytest.mark.parametrize("headers", [{}, {"X-Reviewer-Token": "wrong"}])
def test_reviewer_endpoints_require_the_token(reviews, headers):
    ticket = _escalate(reviews)

    assert client.post(f"/tickets/{ticket}/answer", json={"answer": "x"}, headers=headers).status_code == 401
    assert client.get("/reviews/pending", headers=headers).status_code == 401
    assert reviews.lam.calls == []
    assert f"reviews/answers/ticket-{ticket}.json" not in reviews.s3.objects


def test_reviewer_endpoints_are_disabled_without_a_configured_token(reviews, monkeypatch):
    monkeypatch.setattr(api_module, "settings", SimpleNamespace(**{**vars(reviews.settings), "reviewer_token": ""}))
    ticket = _escalate(reviews)

    assert client.post(f"/tickets/{ticket}/answer", json={"answer": "x"}, headers=HEADERS).status_code == 503
    assert client.get("/reviews/pending", headers=HEADERS).status_code == 503


def test_pending_list_shows_unanswered_tickets_high_priority_first(reviews):
    normal = _escalate(reviews, "a normal question")
    upset = _escalate(reviews, "this is terrible, nobody helps me", sentiment="NEGATIVE")
    answered = _escalate(reviews, "an answered question")
    client.post(f"/tickets/{answered}/answer", json={"answer": "ok"}, headers=HEADERS)

    response = client.get("/reviews/pending", headers=HEADERS)

    assert response.status_code == 200
    assert [r["ticket_id"] for r in response.json()] == [upset, normal]
    assert response.json()[0]["priority"] == "high"
    assert response.json()[0]["question"] == "this is terrible, nobody helps me"


def test_reviewer_answer_is_refused_when_the_backend_is_a2i(reviews, monkeypatch):
    monkeypatch.setattr(human_review, "REVIEW_BACKEND", "a2i")

    response = client.post(f"/tickets/{'a' * 32}/answer", json={"answer": "x"}, headers=HEADERS)

    assert response.status_code == 400


def test_fetch_reports_error_when_nothing_is_stored(reviews):
    assert human_review.fetch_completed_answer("ticket-unknown")[0] == human_review.ERROR
