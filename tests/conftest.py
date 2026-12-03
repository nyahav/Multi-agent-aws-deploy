"""Shared fakes for tests that run the real LangGraph workflow without AWS.

``workflow`` replaces every AWS client used by app.main with a scripted fake and
builds a fresh graph on an in-memory checkpointer, so a test exercises the real
nodes, routing and interrupt/resume logic and only the network is simulated.
"""

import json
from types import SimpleNamespace

import pytest

TICKET = "a" * 32  # a valid ticket id (32 lowercase hex characters)
FAQ_URI = "s3://test-bucket/faq_1.txt"


class FakeKnowledgeBase:
    """Stands in for the bedrock-agent-runtime client.

    ``script`` is a list with one entry per retrieve() call; each entry is a list of
    (score, text, source_uri) hits. Calls beyond the script return no results.
    """

    def __init__(self):
        self.script = []
        self.queries = []
        self.error = None

    def retrieve(self, **kwargs):
        self.queries.append(kwargs["retrievalQuery"]["text"])
        if self.error is not None:
            raise self.error
        hits = self.script.pop(0) if self.script else []
        return {
            "retrievalResults": [
                {
                    "content": {"text": text},
                    "score": score,
                    "location": {"s3Location": {"uri": uri}},
                }
                for score, text, uri in hits
            ]
        }


class FakeComprehend:
    def __init__(self):
        self.sentiment = "NEUTRAL"

    def detect_sentiment(self, **kwargs):
        return {"Sentiment": self.sentiment}


class FakeA2I:
    def __init__(self):
        self.calls = []
        self.error = None

    def start_human_loop(self, **kwargs):
        self.calls.append(kwargs)
        if self.error is not None:
            raise self.error
        return {"HumanLoopArn": "arn:test"}

    @property
    def loop_inputs(self):
        return [json.loads(call["HumanLoopInput"]["InputContent"]) for call in self.calls]


class FakeConverse:
    """Replacement for app.main._converse: answers query rewrites and final answers."""

    def __init__(self):
        self.kinds = []  # "rewrite" / "generate", in call order
        self.rewrite_text = "rewritten search query"
        self.rewrite_error = None
        self.answer_text = "Generated answer."
        self.generate_calls = []

    def __call__(self, **kwargs):
        system = kwargs["system"][0]["text"]
        if "search query" in system:
            self.kinds.append("rewrite")
            if self.rewrite_error is not None:
                raise self.rewrite_error
            text = self.rewrite_text
        else:
            self.kinds.append("generate")
            self.generate_calls.append(kwargs)
            text = self.answer_text
        return {
            "stopReason": "end_turn",
            "output": {"message": {"role": "assistant", "content": [{"text": text}]}},
        }


@pytest.fixture
def workflow(monkeypatch):
    from app import human_review, main
    from app.checkpointing import make_checkpointer

    env = SimpleNamespace(
        main=main,
        kb=FakeKnowledgeBase(),
        comprehend=FakeComprehend(),
        a2i=FakeA2I(),
        llm=FakeConverse(),
    )
    monkeypatch.setattr(main, "bedrock_agent_runtime", env.kb)
    monkeypatch.setattr(main, "comprehend", env.comprehend)
    monkeypatch.setattr(main, "a2i", env.a2i)
    # The existing workflow tests drive the A2I path; tests/test_review_s3.py covers the default.
    monkeypatch.setattr(human_review, "REVIEW_BACKEND", "a2i")
    monkeypatch.setattr(main, "_converse", env.llm)
    monkeypatch.setattr(main, "GUARDRAIL_ID", "test-guardrail")
    monkeypatch.setattr(main, "GUARDRAIL_VERSION", "1")
    monkeypatch.setattr(main, "FLOW_ARN", "arn:aws:sagemaker:eu-west-1:123456789012:flow-definition/test")
    monkeypatch.setattr(main, "KB_CONFIDENCE_THRESHOLD", 0.75)
    monkeypatch.setattr(main, "KB_MAX_RETRIEVAL_ATTEMPTS", 2)
    monkeypatch.setattr(main, "NEGATIVE_SENTIMENT_MARGIN", 0.05)

    env.graph = main.build_graph(make_checkpointer(SimpleNamespace(checkpoint_backend="memory")))

    def config(ticket=TICKET):
        return {"configurable": {"thread_id": ticket}}

    def ask(question="How do I reset my password?", ticket=TICKET):
        """Run the graph for one question and return the resulting state snapshot."""
        env.graph.invoke({"question": question, "ticket_id": ticket}, config(ticket))
        return env.graph.get_state(config(ticket))

    env.config = config
    env.ask = ask
    return env
