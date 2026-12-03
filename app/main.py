"""LangGraph workflow for the customer-support service.

Flow (see docs/AGENT_WORKFLOW.md for the full description)::

    supervisor ─┬─> kb ────────┐
                └─> sentiment ─┴─> join_results ──> route_after_retrieval
                                                     ├─ generator ──────────────> END
                                                     ├─ rewrite ──> kb (retry once)
                                                     │          └─> escalate (rewrite failed)
                                                     └─ escalate ─> await_human_review ─> END

* ``kb`` retrieves from the Bedrock Knowledge Base and keeps the *best* result
  across attempts.
* ``route_after_retrieval`` is the policy: answer when confident, otherwise try one
  corrective retrieval (a rewritten query), otherwise escalate. A customer with
  negative sentiment is held to a higher bar and is never made to wait for a retry.
* ``escalate`` opens the human review (an S3 record by default, or a SageMaker A2I loop
  when ``REVIEW_BACKEND=a2i``). ``await_human_review`` then pauses
  the graph with ``interrupt()``; it is resumed with the reviewer's answer.
  These are two nodes on purpose: LangGraph re-runs a node from its first line when
  it resumes, so the side effect (starting the A2I loop) must not live in the node
  that waits.
"""

import json
import logging
import re
import uuid
from typing import TypedDict

from langgraph.graph import END, StateGraph
from langgraph.types import interrupt

from app import human_review, metrics
from app.aws import session as _session
from app.checkpointing import make_checkpointer
from app.config import settings

logger = logging.getLogger("app.main")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

REGION = settings.region
AWS_PROFILE = settings.aws_profile
if isinstance(AWS_PROFILE, str):
    AWS_PROFILE = AWS_PROFILE.strip() or None
KNOWLEDGE_BASE_ID = settings.knowledge_base_id
DATA_SOURCE_ID = settings.data_source_id
DATA_BUCKET = settings.data_bucket
FEEDBACK_BUCKET = settings.feedback_bucket
FLOW_ARN = settings.flow_arn
KB_NUM_RESULTS = settings.kb_num_results
KB_OVERRIDE_SEARCH_TYPE = "SEMANTIC"
KB_CONFIDENCE_THRESHOLD = settings.kb_confidence_threshold
KB_MAX_RETRIEVAL_ATTEMPTS = settings.kb_max_retrieval_attempts
NEGATIVE_SENTIMENT_MARGIN = settings.negative_sentiment_margin
GUARDRAIL_ID = settings.guardrail_id
GUARDRAIL_VERSION = settings.guardrail_version

bedrock_agent_runtime = _session.client("bedrock-agent-runtime")
bedrock_runtime = _session.client("bedrock-runtime")
comprehend = _session.client("comprehend")
a2i = _session.client("sagemaker-a2i-runtime")

# --------------------------------------------------------------------------
# Messages and prompts
# --------------------------------------------------------------------------

NO_FAQ = "No relevant FAQ found."
KB_ERROR = "Error retrieving from knowledge base."
_NO_KB_SENTINELS = (NO_FAQ, KB_ERROR)

NO_KB_ANSWER = (
    "I don't have enough information in our knowledge base to answer this accurately. "
    "I'm escalating your question to our support team for a reliable response."
)
FALLBACK_ANSWER = (
    "I wasn't able to generate a reliable answer based on our knowledge base. "
    "Please contact our support team directly for assistance."
)
ESCALATED_MESSAGE = (
    "Your question has been escalated to our human review team. "
    "The answer will be automatically added to our knowledge base once reviewed."
)
ESCALATED_PRIORITY_MESSAGE = (
    "I'm sorry you're having a difficult experience. Your question has been escalated "
    "with priority to our human review team, and the answer will be added to our "
    "knowledge base once reviewed."
)
ESCALATION_FAILED_MESSAGE = (
    "I couldn't reach our review team right now. "
    "Please contact our support team directly for assistance."
)

GENERATOR_SYSTEM_PROMPT = (
    "You are a helpful and empathetic customer support agent. "
    "You MUST base your response ONLY on the FAQ Answer provided below. "
    "Do NOT add information that is not present in the FAQ Answer. "
    "If the FAQ Answer does not fully address the question, say so honestly "
    "and suggest the customer contact the support team directly. "
    "Do NOT speculate, invent details, or answer from general knowledge."
)

REWRITE_SYSTEM_PROMPT = (
    "You rewrite a customer's message as a short search query for a FAQ knowledge base. "
    "Fix spelling, expand abbreviations, and drop greetings and emotional language. "
    "Use only words and ideas that are in the customer's message. Do NOT add the name of the "
    "company or platform, and do not add any product, feature or topic the customer did not "
    "mention. "
    "Reply with the search query only: one line, no quotes, no explanation."
)


# --------------------------------------------------------------------------
# State
# --------------------------------------------------------------------------

class AgentState(TypedDict, total=False):
    question: str            # the customer's message, as asked
    ticket_id: str           # identifies this request; also the LangGraph thread id
    search_query: str        # what is sent to retrieval (starts as the question)
    kb_answer: str           # best FAQ text found so far
    kb_source: str           # S3 URI of the FAQ document behind kb_answer
    confidence: float        # retrieval score of kb_answer
    retrieval_attempts: int
    rewrite_ok: bool         # the last rewrite produced a new, usable query
    sentiment: str           # Comprehend: POSITIVE | NEGATIVE | NEUTRAL | MIXED
    priority: str            # normal | high (high for negative sentiment)
    final_answer: str
    outcome: str             # answered | escalated | escalation_failed | human_answered
    loop_name: str           # A2I human loop name (set when escalated)
    human_answer: str


# --------------------------------------------------------------------------
# Bedrock helpers
# --------------------------------------------------------------------------

def _converse(**kwargs):
    """Single entry point for Bedrock Converse calls (replaced in tests)."""
    return bedrock_runtime.converse(**kwargs)


def _response_text(response) -> str:
    blocks = response.get("output", {}).get("message", {}).get("content", [])
    return "".join(block.get("text", "") for block in blocks).strip()


# --------------------------------------------------------------------------
# Node: supervisor
# --------------------------------------------------------------------------

def supervisor(state: AgentState):
    """Entry node. Normalises the input and initialises the workflow state.

    It makes no decisions: routing lives in ``route_after_retrieval``. Keeping the
    initialisation here means every other node can rely on the keys existing.
    """
    question = (state.get("question") or "").strip()
    logger.info("Supervisor: starting workflow (question length %d)", len(question))
    return {
        "question": question,
        "search_query": question,
        "retrieval_attempts": 0,
        "rewrite_ok": False,
        "priority": "normal",
        "outcome": "",
    }


# --------------------------------------------------------------------------
# Node: knowledge base retrieval
# --------------------------------------------------------------------------

def retrieve(query: str) -> list:
    """Query the Knowledge Base. Returns hits sorted best-first.

    Each hit is ``{"text", "score", "source"}``. Raises on AWS errors.
    """
    response = bedrock_agent_runtime.retrieve(
        knowledgeBaseId=KNOWLEDGE_BASE_ID,
        retrievalQuery={"text": query},
        retrievalConfiguration={
            "vectorSearchConfiguration": {
                "numberOfResults": KB_NUM_RESULTS,
                "overrideSearchType": KB_OVERRIDE_SEARCH_TYPE,
            }
        },
    )
    hits = [
        {
            "text": result.get("content", {}).get("text", ""),
            "score": float(result.get("score", 0.0)),
            "source": result.get("location", {}).get("s3Location", {}).get("uri", ""),
        }
        for result in response.get("retrievalResults", [])
    ]
    hits.sort(key=lambda hit: hit["score"], reverse=True)
    return hits


def knowledge_agent(state: AgentState):
    """Retrieve for ``search_query`` and keep the best result across attempts."""
    attempts = state.get("retrieval_attempts", 0)
    query = state.get("search_query") or state.get("question", "")
    logger.info("KB: attempt %d for query %r", attempts + 1, query[:80])

    update = {"retrieval_attempts": attempts + 1}
    try:
        hits = retrieve(query)
        failed = False
    except Exception as exc:  # network / AWS path
        logger.exception("KB error: %s", exc)
        hits, failed = [], True

    if hits:
        top = hits[0]
        previous = state.get("confidence", 0.0)
        improved = top["score"] > previous
        if attempts == 0 or improved:
            update.update(kb_answer=top["text"], confidence=top["score"], kb_source=top["source"])
        logger.info("KB: top score %.2f (previous %.2f)", top["score"], previous if attempts else 0.0)
        if attempts > 0:
            metrics.QUERY_REWRITES.labels("improved" if improved else "no_gain").inc()
    elif attempts == 0:
        update.update(
            kb_answer=KB_ERROR if failed else NO_FAQ,
            confidence=0.0,
            kb_source="",
        )
    elif attempts > 0:
        metrics.QUERY_REWRITES.labels("no_gain").inc()

    return update


# --------------------------------------------------------------------------
# Node: sentiment
# --------------------------------------------------------------------------

def sentiment_agent(state: AgentState):
    text = state.get("question", "")
    sentiment = "NEUTRAL"
    try:
        response = comprehend.detect_sentiment(Text=text, LanguageCode="en")
        sentiment = response.get("Sentiment", "NEUTRAL")
        logger.info("Sentiment: %s", sentiment)
    except Exception as exc:  # network / AWS path
        logger.exception("Sentiment error: %s", exc)
    return {"sentiment": sentiment}


def join_results(state: AgentState):
    """Barrier: runs once retrieval and sentiment have both reported.

    It makes no decision. It returns a no-op write (the same value) rather than an
    empty update, so routing never depends on how a LangGraph version treats a node
    that returns nothing.
    """
    return {"retrieval_attempts": state.get("retrieval_attempts", 0)}


# --------------------------------------------------------------------------
# Routing policy
# --------------------------------------------------------------------------

def route_after_retrieval(state: AgentState) -> str:
    """Decide what happens after retrieval. Returns generator | rewrite | human.

    * Confident enough -> answer. A customer with NEGATIVE sentiment needs a higher
      score (threshold + NEGATIVE_SENTIMENT_MARGIN): a wrong answer costs more when
      the customer is already upset.
    * Not confident, neutral customer, attempts left -> rewrite the query and retry.
    * Otherwise -> human review. Negative-sentiment customers skip the retry.
    """
    score = state.get("confidence", 0.0)
    negative = state.get("sentiment") == "NEGATIVE"
    required = KB_CONFIDENCE_THRESHOLD + (NEGATIVE_SENTIMENT_MARGIN if negative else 0.0)

    if score >= required:
        logger.info("Router: %.2f >= %.2f -> answer", score, required)
        return "generator"
    if negative:
        logger.info("Router: %.2f < %.2f, negative sentiment -> human (no retry)", score, required)
        return "human"
    if state.get("retrieval_attempts", 0) < KB_MAX_RETRIEVAL_ATTEMPTS:
        logger.info("Router: %.2f < %.2f -> rewrite and retry", score, required)
        return "rewrite"
    logger.info("Router: %.2f < %.2f, attempts exhausted -> human", score, required)
    return "human"


def route_after_rewrite(state: AgentState) -> str:
    return "kb" if state.get("rewrite_ok") else "human"


def route_after_escalation(state: AgentState) -> str:
    return "wait" if state.get("outcome") == "escalated" else "done"


# --------------------------------------------------------------------------
# Node: query rewrite (corrective retrieval)
# --------------------------------------------------------------------------

def _clean_query(raw: str) -> str:
    """Reduce model output to a single short line suitable as a search query."""
    line = (raw or "").strip().splitlines()[0] if (raw or "").strip() else ""
    line = line.strip().strip("\"'`")
    line = re.sub(r"\s+", " ", line)
    return line[:200]


def rewrite_query(state: AgentState):
    """Ask the LLM for a better search query. Sets ``rewrite_ok`` accordingly.

    The result is only ever used as a retrieval query; it is never shown to the
    customer, so it does not need the answer guardrail.
    """
    question = state.get("question", "")
    previous = state.get("search_query") or question
    try:
        response = _converse(
            modelId=settings.llm_model_id,
            system=[{"text": REWRITE_SYSTEM_PROMPT}],
            messages=[{"role": "user", "content": [{"text": question}]}],
            inferenceConfig={"maxTokens": 80, "temperature": 0},
        )
        candidate = _clean_query(_response_text(response))
    except Exception as exc:
        logger.exception("Rewrite error: %s", exc)
        metrics.QUERY_REWRITES.labels("failed").inc()
        return {"rewrite_ok": False}

    if not candidate or candidate.lower() == previous.lower():
        logger.info("Rewrite: no new query produced")
        metrics.QUERY_REWRITES.labels("unchanged").inc()
        return {"rewrite_ok": False}

    logger.info("Rewrite: %r -> %r", previous[:60], candidate[:60])
    return {"search_query": candidate, "rewrite_ok": True}


# --------------------------------------------------------------------------
# Node: answer generation (guarded)
# --------------------------------------------------------------------------

def generate_final_answer(state: AgentState):
    logger.info("Generator: synthesising answer")
    kb_answer = state.get("kb_answer", "")

    # Never let the LLM improvise when the KB has nothing usable.
    if not kb_answer or kb_answer in _NO_KB_SENTINELS:
        logger.info("Generator: no usable KB answer, skipping LLM")
        return {"final_answer": NO_KB_ANSWER, "outcome": "answered"}

    # Fail closed: never call the model without the guardrail that checks its output.
    if not GUARDRAIL_ID or not GUARDRAIL_VERSION:
        logger.error("Generator: GUARDRAIL_ID / GUARDRAIL_VERSION not configured; refusing to answer")
        return {"final_answer": FALLBACK_ANSWER, "outcome": "answered"}

    question = state.get("question", "")
    user_text = (
        f"Customer Question: {question}\n"
        f"Detected Sentiment: {state.get('sentiment', 'NEUTRAL')}\n"
        f"FAQ Answer: {kb_answer}\n\n"
        "Write a polite, professional response using only the FAQ Answer above."
    )
    # Tag the grounding source and the query so contextual grounding is evaluated;
    # plain text is not checked.
    messages = [{
        "role": "user",
        "content": [
            {"guardContent": {"text": {"text": kb_answer, "qualifiers": ["grounding_source"]}}},
            {"guardContent": {"text": {"text": question, "qualifiers": ["query"]}}},
            {"text": user_text},
        ],
    }]

    try:
        response = _converse(
            modelId=settings.llm_model_id,
            system=[{"text": GENERATOR_SYSTEM_PROMPT}],
            messages=messages,
            inferenceConfig={"maxTokens": 512, "temperature": 0},
            guardrailConfig={
                "guardrailIdentifier": GUARDRAIL_ID,
                "guardrailVersion": GUARDRAIL_VERSION,
                "trace": "enabled",
            },
        )
    except Exception as exc:
        logger.exception("LLM error: %s", exc)
        return {"final_answer": FALLBACK_ANSWER, "outcome": "answered"}

    # A guardrail intervention returns Bedrock's blocked-output text. That is not an answer.
    if response.get("stopReason") == "guardrail_intervened":
        logger.warning("Generator: guardrail intervened; returning fallback")
        return {"final_answer": FALLBACK_ANSWER, "outcome": "answered"}

    text = _response_text(response)
    if not text:
        logger.warning("Generator: empty model output; returning fallback")
        return {"final_answer": FALLBACK_ANSWER, "outcome": "answered"}

    logger.info("Generator: answer generated (%d chars)", len(text))
    return {"final_answer": text, "outcome": "answered"}


# --------------------------------------------------------------------------
# Nodes: human escalation (start the review, then wait for it)
# --------------------------------------------------------------------------

def escalate_to_human(state: AgentState):
    """Open the human review (S3 record, or an A2I loop). Runs exactly once per escalation.

    This node must stay free of ``interrupt()``: a resumed graph re-executes the
    *waiting* node from its start, and re-running this one would open a second
    review task.
    """
    ticket_id = state.get("ticket_id") or uuid.uuid4().hex
    priority = "high" if state.get("sentiment") == "NEGATIVE" else "normal"
    # A2I loop names: lowercase letters, digits and hyphens, at most 63 characters.
    loop_name = f"ticket-{ticket_id}"

    review_input = {
        "question": state.get("question", ""),
        "search_query": state.get("search_query", ""),
        "faq_suggestion": state.get("kb_answer", ""),
        "confidence": state.get("confidence", 0.0),
        "sentiment": state.get("sentiment", "NEUTRAL"),
        "priority": priority,
        "ticket_id": ticket_id,
    }

    try:
        if human_review.REVIEW_BACKEND == "s3":
            human_review.open_review(loop_name, review_input)
        else:
            a2i.start_human_loop(
                HumanLoopName=loop_name,
                FlowDefinitionArn=FLOW_ARN,
                HumanLoopInput={"InputContent": json.dumps(review_input)},
            )
    except Exception as exc:  # network / AWS path
        logger.exception("Escalation error: %s", exc)
        metrics.HUMAN_ESCALATIONS.labels(priority, "failed").inc()
        return {
            "final_answer": ESCALATION_FAILED_MESSAGE,
            "outcome": "escalation_failed",
            "priority": priority,
            "loop_name": "",
        }

    logger.info("Escalation started: loop %s (priority %s)", loop_name, priority)
    metrics.HUMAN_ESCALATIONS.labels(priority, "started").inc()
    return {
        "final_answer": ESCALATED_PRIORITY_MESSAGE if priority == "high" else ESCALATED_MESSAGE,
        "outcome": "escalated",
        "priority": priority,
        "loop_name": loop_name,
    }


def await_human_review(state: AgentState):
    """Pause the graph until the reviewer's answer is supplied.

    The first run raises ``GraphInterrupt`` and the graph state is checkpointed.
    On resume LangGraph re-runs this node and ``interrupt()`` returns the value
    passed in ``Command(resume=...)``. Keep this node free of side effects.
    """
    answer = interrupt({
        "ticket_id": state.get("ticket_id"),
        "loop_name": state.get("loop_name"),
        "question": state.get("question"),
    })
    text = str(answer).strip()
    return {"human_answer": text, "final_answer": text, "outcome": "human_answered"}


# --------------------------------------------------------------------------
# Graph
# --------------------------------------------------------------------------

def build_graph(checkpointer=None):
    """Assemble and compile the workflow. A checkpointer is required for escalation."""
    graph = StateGraph(AgentState)

    graph.add_node("supervisor", supervisor)
    graph.add_node("kb", knowledge_agent)
    graph.add_node("sentiment", sentiment_agent)
    graph.add_node("join_results", join_results)
    graph.add_node("rewrite", rewrite_query)
    graph.add_node("generator", generate_final_answer)
    graph.add_node("escalate", escalate_to_human)
    graph.add_node("await_human_review", await_human_review)

    graph.set_entry_point("supervisor")
    graph.add_edge("supervisor", "kb")
    graph.add_edge("supervisor", "sentiment")
    # Separate edges (not a list): join_results runs whenever kb OR sentiment finished
    # in the previous step. That is what lets the retry loop re-enter via kb alone.
    graph.add_edge("kb", "join_results")
    graph.add_edge("sentiment", "join_results")

    graph.add_conditional_edges("join_results", route_after_retrieval, {
        "generator": "generator",
        "rewrite": "rewrite",
        "human": "escalate",
    })
    graph.add_conditional_edges("rewrite", route_after_rewrite, {
        "kb": "kb",
        "human": "escalate",
    })
    graph.add_conditional_edges("escalate", route_after_escalation, {
        "wait": "await_human_review",
        "done": END,
    })
    graph.add_edge("generator", END)
    graph.add_edge("await_human_review", END)

    return graph.compile(checkpointer=checkpointer)


checkpointer = make_checkpointer(settings)
app = build_graph(checkpointer)
