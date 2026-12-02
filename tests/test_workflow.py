"""The LangGraph workflow end to end, with every AWS client faked (see conftest.py).

Covers the routing policy (answer / rewrite and retry / escalate), sentiment-aware
thresholds, and the pause and resume of an escalated question.
"""

from types import SimpleNamespace

import pytest
from langgraph.types import Command

from app import main
from app.checkpointing import make_checkpointer

FAQ_1 = "s3://test-bucket/faq_1.txt"
FAQ_2 = "s3://test-bucket/faq_2.txt"
FAQ_3 = "s3://test-bucket/faq_3.txt"
TICKET = "a" * 32


# --------------------------------------------------------------------------
# Answer path
# --------------------------------------------------------------------------

def test_confident_retrieval_answers_directly(workflow):
    workflow.kb.script = [[(0.9, "Q: reset?\nA: Use Forgot Password.", FAQ_1)]]
    workflow.llm.answer_text = "Tap Forgot Password on the login screen."

    snapshot = workflow.ask("How do I reset my password?")

    assert snapshot.next == ()
    assert snapshot.values["outcome"] == "answered"
    assert snapshot.values["final_answer"] == "Tap Forgot Password on the login screen."
    assert snapshot.values["kb_source"] == FAQ_1
    assert workflow.kb.queries == ["How do I reset my password?"]  # one retrieval, no retry
    assert workflow.llm.kinds == ["generate"]  # no rewrite
    assert workflow.a2i.calls == []


def test_supervisor_normalises_the_question(workflow):
    workflow.kb.script = [[(0.9, "faq", FAQ_1)]]
    snapshot = workflow.ask("   How do I reset my password?  \n")
    assert snapshot.values["question"] == "How do I reset my password?"
    assert workflow.kb.queries == ["How do I reset my password?"]


# --------------------------------------------------------------------------
# Corrective retrieval
# --------------------------------------------------------------------------

def test_low_confidence_rewrites_the_query_and_retries(workflow):
    workflow.kb.script = [
        [(0.40, "weak match", FAQ_2)],
        [(0.90, "strong match", FAQ_3)],
    ]
    workflow.llm.rewrite_text = "which stock exchanges are available"

    snapshot = workflow.ask("uh where can i trade??")

    assert workflow.kb.queries == ["uh where can i trade??", "which stock exchanges are available"]
    assert workflow.llm.kinds == ["rewrite", "generate"]
    assert snapshot.values["retrieval_attempts"] == 2
    assert snapshot.values["kb_answer"] == "strong match"
    assert snapshot.values["confidence"] == pytest.approx(0.90)
    assert snapshot.values["kb_source"] == FAQ_3
    assert snapshot.values["outcome"] == "answered"
    assert workflow.a2i.calls == []


def test_retry_keeps_the_best_result_when_the_rewrite_is_worse(workflow):
    workflow.kb.script = [
        [(0.60, "first attempt", FAQ_1)],
        [(0.30, "worse attempt", FAQ_2)],
    ]

    snapshot = workflow.ask("something vague")

    # Still below the threshold after the retry, so it escalates, but with the best hit.
    assert snapshot.values["kb_answer"] == "first attempt"
    assert snapshot.values["confidence"] == pytest.approx(0.60)
    assert snapshot.values["kb_source"] == FAQ_1
    assert snapshot.values["retrieval_attempts"] == 2
    assert snapshot.values["outcome"] == "escalated"


def test_attempts_are_capped_by_configuration(workflow, monkeypatch):
    monkeypatch.setattr(main, "KB_MAX_RETRIEVAL_ATTEMPTS", 1)
    workflow.kb.script = [[(0.40, "weak", FAQ_2)]]

    snapshot = workflow.ask("something vague")

    assert workflow.kb.queries == ["something vague"]  # no retry allowed
    assert workflow.llm.kinds == []  # no rewrite call either
    assert snapshot.values["outcome"] == "escalated"


def test_rewrite_failure_escalates_without_a_second_retrieval(workflow):
    workflow.kb.script = [[(0.40, "weak", FAQ_2)]]
    workflow.llm.rewrite_error = RuntimeError("throttled")

    snapshot = workflow.ask("something vague")

    assert workflow.kb.queries == ["something vague"]
    assert snapshot.values["outcome"] == "escalated"
    assert len(workflow.a2i.calls) == 1


def test_rewrite_identical_to_the_question_is_not_retried(workflow):
    workflow.kb.script = [[(0.40, "weak", FAQ_2)]]
    workflow.llm.rewrite_text = "SOMETHING VAGUE"

    snapshot = workflow.ask("something vague")

    assert workflow.kb.queries == ["something vague"]
    assert snapshot.values["outcome"] == "escalated"


def test_kb_failure_still_reaches_a_human(workflow):
    workflow.kb.error = RuntimeError("kb down")

    snapshot = workflow.ask("anything")

    assert snapshot.values["kb_answer"] == main.KB_ERROR
    assert snapshot.values["confidence"] == 0.0
    assert snapshot.values["outcome"] == "escalated"


# --------------------------------------------------------------------------
# Sentiment-aware routing
# --------------------------------------------------------------------------

@pytest.mark.parametrize(
    "sentiment, expected_outcome",
    [
        ("NEUTRAL", "answered"),
        ("POSITIVE", "answered"),
        ("MIXED", "answered"),
        ("NEGATIVE", "escalated"),  # 0.78 clears 0.75 but not 0.75 + 0.05
    ],
)
def test_negative_sentiment_needs_a_higher_score_to_be_answered(workflow, sentiment, expected_outcome):
    workflow.comprehend.sentiment = sentiment
    workflow.kb.script = [[(0.78, "faq text", FAQ_1)]]

    snapshot = workflow.ask("my account question")

    assert snapshot.values["outcome"] == expected_outcome


def test_negative_sentiment_skips_the_retry_and_raises_priority(workflow):
    workflow.comprehend.sentiment = "NEGATIVE"
    workflow.kb.script = [[(0.60, "weak", FAQ_2)]]

    snapshot = workflow.ask("this is awful, fix it now")

    assert workflow.llm.kinds == []  # no rewrite: do not make an upset customer wait
    assert len(workflow.kb.queries) == 1
    assert snapshot.values["outcome"] == "escalated"
    assert snapshot.values["priority"] == "high"
    assert snapshot.values["final_answer"] == main.ESCALATED_PRIORITY_MESSAGE
    assert workflow.a2i.loop_inputs[0]["priority"] == "high"


def test_negative_sentiment_with_high_confidence_is_still_answered(workflow):
    workflow.comprehend.sentiment = "NEGATIVE"
    workflow.kb.script = [[(0.92, "faq text", FAQ_1)]]

    snapshot = workflow.ask("this is awful but how do I reset my password")

    assert snapshot.values["outcome"] == "answered"


def test_margin_of_zero_disables_the_stricter_threshold(workflow, monkeypatch):
    monkeypatch.setattr(main, "NEGATIVE_SENTIMENT_MARGIN", 0.0)
    workflow.comprehend.sentiment = "NEGATIVE"
    workflow.kb.script = [[(0.78, "faq text", FAQ_1)]]

    snapshot = workflow.ask("upset but answerable")

    assert snapshot.values["outcome"] == "answered"


# --------------------------------------------------------------------------
# Escalation: start the review, then pause
# --------------------------------------------------------------------------

def test_escalation_starts_one_review_and_pauses_the_graph(workflow):
    workflow.kb.script = [[(0.40, "weak", FAQ_2)], [(0.45, "still weak", FAQ_2)]]

    snapshot = workflow.ask("something the FAQ does not cover")

    assert snapshot.next == ("await_human_review",)  # paused, waiting for the reviewer
    assert snapshot.values["outcome"] == "escalated"
    assert snapshot.values["final_answer"] == main.ESCALATED_MESSAGE
    assert snapshot.values["loop_name"] == f"ticket-{TICKET}"

    assert len(workflow.a2i.calls) == 1
    call = workflow.a2i.calls[0]
    assert call["HumanLoopName"] == f"ticket-{TICKET}"
    assert call["FlowDefinitionArn"].endswith("flow-definition/test")
    review = workflow.a2i.loop_inputs[0]
    assert review["question"] == "something the FAQ does not cover"
    assert review["ticket_id"] == TICKET
    assert review["priority"] == "normal"
    assert review["confidence"] == pytest.approx(0.45)


def test_loop_name_is_valid_for_a2i(workflow):
    workflow.kb.script = [[(0.1, "weak", FAQ_2)], [(0.1, "weak", FAQ_2)]]
    snapshot = workflow.ask("anything")
    name = snapshot.values["loop_name"]
    assert len(name) <= 63
    assert all(ch.islower() or ch.isdigit() or ch == "-" for ch in name)


def test_resume_delivers_the_reviewer_answer_without_a_second_review(workflow):
    workflow.kb.script = [[(0.40, "weak", FAQ_2)], [(0.45, "weak", FAQ_2)]]
    paused = workflow.ask("something the FAQ does not cover")
    assert paused.next == ("await_human_review",)

    workflow.graph.invoke(Command(resume="Call the branch on Sunday."), workflow.config())
    finished = workflow.graph.get_state(workflow.config())

    assert finished.next == ()
    assert finished.values["final_answer"] == "Call the branch on Sunday."
    assert finished.values["human_answer"] == "Call the branch on Sunday."
    assert finished.values["outcome"] == "human_answered"
    # LangGraph re-runs the waiting node on resume; that must not reopen the review.
    assert len(workflow.a2i.calls) == 1


def test_escalation_failure_does_not_pause(workflow):
    workflow.kb.script = [[(0.40, "weak", FAQ_2)], [(0.40, "weak", FAQ_2)]]
    workflow.a2i.error = RuntimeError("a2i unavailable")

    snapshot = workflow.ask("something the FAQ does not cover")

    assert snapshot.next == ()  # nothing to wait for
    assert snapshot.values["outcome"] == "escalation_failed"
    assert snapshot.values["final_answer"] == main.ESCALATION_FAILED_MESSAGE
    assert snapshot.values["loop_name"] == ""


def test_concurrent_tickets_do_not_share_state(workflow):
    first, second = "1" * 32, "2" * 32
    workflow.kb.script = [
        [(0.40, "weak", FAQ_2)], [(0.40, "weak", FAQ_2)],   # first: escalates
        [(0.90, "strong", FAQ_1)],                           # second: answered
    ]
    paused = workflow.ask("hard question", ticket=first)
    answered = workflow.ask("easy question", ticket=second)

    assert paused.next == ("await_human_review",)
    assert answered.next == ()
    assert paused.values["loop_name"] == f"ticket-{first}"
    assert answered.values["outcome"] == "answered"


# --------------------------------------------------------------------------
# Routing policy as a pure function
# --------------------------------------------------------------------------

@pytest.mark.parametrize(
    "state, expected",
    [
        ({"confidence": 0.75, "retrieval_attempts": 1, "sentiment": "NEUTRAL"}, "generator"),
        ({"confidence": 0.74, "retrieval_attempts": 1, "sentiment": "NEUTRAL"}, "rewrite"),
        ({"confidence": 0.74, "retrieval_attempts": 2, "sentiment": "NEUTRAL"}, "human"),
        ({"confidence": 0.79, "retrieval_attempts": 1, "sentiment": "NEGATIVE"}, "human"),
        ({"confidence": 0.81, "retrieval_attempts": 1, "sentiment": "NEGATIVE"}, "generator"),
        ({"confidence": 0.0, "retrieval_attempts": 1}, "rewrite"),
    ],
)
def test_route_after_retrieval(state, expected, monkeypatch):
    monkeypatch.setattr(main, "KB_CONFIDENCE_THRESHOLD", 0.75)
    monkeypatch.setattr(main, "KB_MAX_RETRIEVAL_ATTEMPTS", 2)
    monkeypatch.setattr(main, "NEGATIVE_SENTIMENT_MARGIN", 0.05)
    assert main.route_after_retrieval(state) == expected


@pytest.mark.parametrize(
    "raw, expected",
    [
        ("  stock exchanges available  ", "stock exchanges available"),
        ('"quoted query"', "quoted query"),
        ("first line\nsecond line", "first line"),
        ("many    spaces   here", "many spaces here"),
        ("", ""),
        ("x" * 500, "x" * 200),
    ],
)
def test_clean_query(raw, expected):
    assert main._clean_query(raw) == expected


# --------------------------------------------------------------------------
# Checkpointer factory
# --------------------------------------------------------------------------

def test_memory_checkpointer_supports_thread_deletion():
    saver = make_checkpointer(SimpleNamespace(checkpoint_backend="memory"))
    assert hasattr(saver, "delete_thread")


def test_unknown_checkpoint_backend_is_rejected():
    with pytest.raises(ValueError, match="Unsupported CHECKPOINT_BACKEND"):
        make_checkpointer(SimpleNamespace(checkpoint_backend="redis"))
