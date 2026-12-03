"""
test_guardrails.py
==================
Guardrail and grounding behaviour of the answer generator.

Offline tests (run by default) replace the Bedrock call, so they check the
generator's own logic: escalation, fail-closed behaviour, guardrail
interventions, and the request that is sent to Bedrock.

Live tests call real AWS services. They are skipped unless RUN_LIVE_AWS=1 and
need the environment from .env.example. The live pipeline tests can create a
real A2I human-review task when an answer is escalated.

Run offline:  python -m pytest tests/test_guardrails.py -q
Run live:     RUN_LIVE_AWS=1 python -m pytest tests/test_guardrails.py -q
"""

import os

import pytest

from app import main
from app.main import FALLBACK_ANSWER, NO_KB_ANSWER, generate_final_answer

LIVE = pytest.mark.skipif(
    os.getenv("RUN_LIVE_AWS") != "1",
    reason="set RUN_LIVE_AWS=1 to run against real AWS",
)


def _state(kb_answer, confidence=0.9, question="How do I reset my password?"):
    return {
        "question": question,
        "kb_answer": kb_answer,
        "sentiment": "NEUTRAL",
        "confidence": confidence,
        "final_answer": "",
        "next_step": "",
        "loop_name": "",
    }


def _converse_response(text, stop_reason="end_turn"):
    return {
        "stopReason": stop_reason,
        "output": {"message": {"role": "assistant", "content": [{"text": text}]}},
    }


@pytest.fixture
def guardrail_configured(monkeypatch):
    monkeypatch.setattr(main, "GUARDRAIL_ID", "test-guardrail")
    monkeypatch.setattr(main, "GUARDRAIL_VERSION", "1")


@pytest.fixture
def fake_converse(monkeypatch):
    """Replace the Bedrock call; tests set .response or .error and inspect .calls."""

    class Fake:
        def __init__(self):
            self.response = None
            self.error = None
            self.calls = []

        def __call__(self, **kwargs):
            self.calls.append(kwargs)
            if self.error is not None:
                raise self.error
            return self.response

    fake = Fake()
    monkeypatch.setattr(main, "_converse", fake)
    return fake


# --------------------------------------------------------------------------
# Offline: escalation when the KB has nothing usable
# --------------------------------------------------------------------------

@pytest.mark.parametrize("kb_answer", ["No relevant FAQ found.", "Error retrieving from knowledge base.", ""])
def test_no_kb_answer_escalates_without_calling_llm(kb_answer, guardrail_configured, fake_converse):
    result = generate_final_answer(_state(kb_answer))
    assert result["final_answer"] == NO_KB_ANSWER
    assert fake_converse.calls == [], "the model must not be called without a KB answer"


# --------------------------------------------------------------------------
# Offline: fail closed when the guardrail is not configured
# --------------------------------------------------------------------------

def test_missing_guardrail_config_refuses_to_call_llm(monkeypatch, fake_converse):
    monkeypatch.setattr(main, "GUARDRAIL_ID", "")
    monkeypatch.setattr(main, "GUARDRAIL_VERSION", "")
    result = generate_final_answer(_state("Q: reset? A: Use Forgot Password."))
    assert result["final_answer"] == FALLBACK_ANSWER
    assert fake_converse.calls == [], "the model must never run without a guardrail"


# --------------------------------------------------------------------------
# Offline: guardrail interventions must not reach the user as answers
# --------------------------------------------------------------------------

def test_guardrail_intervention_returns_fallback_not_blocked_text(guardrail_configured, fake_converse):
    # Bedrock returns its configured blocked-output message with this stop reason.
    fake_converse.response = _converse_response(
        "Unable to generate a reliable answer. Contact support.",
        stop_reason="guardrail_intervened",
    )
    result = generate_final_answer(_state("Q: reset? A: Use Forgot Password."))
    assert result["final_answer"] == FALLBACK_ANSWER
    assert "Unable to generate" not in result["final_answer"]


def test_empty_model_output_returns_fallback(guardrail_configured, fake_converse):
    fake_converse.response = _converse_response("   ")
    result = generate_final_answer(_state("Q: reset? A: Use Forgot Password."))
    assert result["final_answer"] == FALLBACK_ANSWER


def test_bedrock_error_returns_fallback(guardrail_configured, fake_converse):
    fake_converse.error = RuntimeError("throttled")
    result = generate_final_answer(_state("Q: reset? A: Use Forgot Password."))
    assert result["final_answer"] == FALLBACK_ANSWER


# --------------------------------------------------------------------------
# Offline: a grounded answer passes through, and the request is grounded
# --------------------------------------------------------------------------

def test_grounded_answer_is_returned_and_request_is_tagged_for_grounding(guardrail_configured, fake_converse):
    kb_answer = "Q: Can I get a refund?\nA: Yes, within 30 days of purchase."
    fake_converse.response = _converse_response("Yes, you can get a refund within 30 days of purchase.")

    result = generate_final_answer(_state(kb_answer, question="Can I get a refund?"))

    assert result["final_answer"] == "Yes, you can get a refund within 30 days of purchase."
    assert len(fake_converse.calls) == 1
    call = fake_converse.calls[0]

    # Guardrail is attached with the configured identifier and version.
    assert call["guardrailConfig"]["guardrailIdentifier"] == "test-guardrail"
    assert call["guardrailConfig"]["guardrailVersion"] == "1"

    # The KB text and the question are tagged so contextual grounding is evaluated.
    guard_blocks = [b["guardContent"]["text"] for b in call["messages"][0]["content"] if "guardContent" in b]
    qualifiers = {tuple(block["qualifiers"]): block["text"] for block in guard_blocks}
    assert qualifiers[("grounding_source",)] == kb_answer
    assert qualifiers[("query",)] == "Can I get a refund?"


# --------------------------------------------------------------------------
# Offline: confidence routing
# --------------------------------------------------------------------------

def test_router_sends_high_confidence_to_generator_and_exhausted_low_to_human():
    threshold = main.KB_CONFIDENCE_THRESHOLD
    exhausted = main.KB_MAX_RETRIEVAL_ATTEMPTS
    base = {"sentiment": "NEUTRAL", "retrieval_attempts": exhausted}
    assert main.route_after_retrieval({**base, "confidence": threshold}) == "generator"
    assert main.route_after_retrieval({**base, "confidence": threshold - 0.01}) == "human"


# --------------------------------------------------------------------------
# Live: real AWS (opt-in)
# --------------------------------------------------------------------------

@LIVE
def test_live_guardrail_is_ready():
    import boto3

    session = boto3.Session(region_name=main.REGION, profile_name=main.AWS_PROFILE)
    resp = session.client("bedrock").get_guardrail(
        guardrailIdentifier=main.GUARDRAIL_ID,
        guardrailVersion=main.GUARDRAIL_VERSION,
    )
    assert resp["status"] in ("READY", "ACTIVE")


def _run_live(question):
    """Run the real workflow once on a fresh thread and return its state values."""
    import uuid

    ticket_id = uuid.uuid4().hex
    config = {"configurable": {"thread_id": ticket_id}}
    main.app.invoke({"question": question, "ticket_id": ticket_id}, config)
    return main.app.get_state(config).values


@LIVE
def test_live_high_confidence_question_is_answered():
    # Scores 0.82 against the FAQ set in data/faqs. (A word-for-word password question scores
    # only ~0.65 with S3 Vectors, below the 0.75 threshold; see docs/EVALUATION.md.)
    values = _run_live("What are the trading hours for Tel Aviv, US and European markets?")
    assert values["outcome"] == "answered"
    assert values["confidence"] >= main.KB_CONFIDENCE_THRESHOLD
    assert values["final_answer"] not in ("", FALLBACK_ANSWER, NO_KB_ANSWER)
    assert "tel aviv" in values["final_answer"].lower()


@LIVE
def test_live_out_of_knowledge_question_is_escalated():
    values = _run_live("What is the population of Mars?")
    assert values["outcome"] == "escalated"
    assert values["confidence"] < main.KB_CONFIDENCE_THRESHOLD
    assert "escalated" in values["final_answer"].lower()
