import json
import logging
import time
from typing import TypedDict

import boto3
from langgraph.graph import END, StateGraph

from app.config import _clear_empty_aws_profile_env, settings

logger = logging.getLogger("app.main")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
_clear_empty_aws_profile_env()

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
GUARDRAIL_ID = settings.guardrail_id
GUARDRAIL_VERSION = settings.guardrail_version

session_kwargs = {"region_name": REGION}
if AWS_PROFILE:
    session_kwargs["profile_name"] = AWS_PROFILE

_session = boto3.Session(**session_kwargs)

bedrock_agent_runtime = _session.client("bedrock-agent-runtime")
bedrock_runtime = _session.client("bedrock-runtime")
comprehend = _session.client("comprehend")
a2i = _session.client("sagemaker-a2i-runtime")

NO_KB_ANSWER = (
    "I don't have enough information in our knowledge base to answer this accurately. "
    "I'm escalating your question to our support team for a reliable response."
)
FALLBACK_ANSWER = (
    "I wasn't able to generate a reliable answer based on our knowledge base. "
    "Please contact our support team directly for assistance."
)
_NO_KB_SENTINELS = ("No relevant FAQ found.", "Error retrieving from knowledge base.")

GENERATOR_SYSTEM_PROMPT = (
    "You are a helpful and empathetic customer support agent. "
    "You MUST base your response ONLY on the FAQ Answer provided below. "
    "Do NOT add information that is not present in the FAQ Answer. "
    "If the FAQ Answer does not fully address the question, say so honestly "
    "and suggest the customer contact the support team directly. "
    "Do NOT speculate, invent details, or answer from general knowledge."
)


class AgentState(TypedDict):
    question: str
    kb_answer: str
    sentiment: str
    final_answer: str
    confidence: float
    next_step: str
    loop_name: str

# -----------------------
# Agent 1: Supervisor / Entry Router
# -----------------------
def supervisor_router(state: AgentState):
    """Entry point for the graph – routes to KB and Sentiment agents in parallel."""
    logger.info("Supervisor: Starting orchestration → KB & Sentiment agents.")
    return state

# -----------------------
# Agent 2: Knowledge Base Agent
# -----------------------
def knowledge_agent(state: AgentState):
    query = state["question"]
    logger.info("KB Agent: Searching knowledge base for '%s'...", query)
    kb_answer = "No relevant FAQ found."
    confidence = 0.0
    try:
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
        results = response.get("retrievalResults", [])

        if results:
            top = sorted(results, key=lambda r: r.get("score", 0.0), reverse=True)[0]
            kb_answer = top.get("content", {}).get("text", "")
            confidence = float(top.get("score", 0.0))

        logger.info("KB Agent: Top match score = %.2f", confidence)
    except Exception as exc:  # pragma: no cover - network/AWS path
        logger.exception("KB Agent Error: %s", exc)
        kb_answer = "Error retrieving from knowledge base."
        confidence = 0.0

    return {"kb_answer": kb_answer, "confidence": confidence}

# -----------------------
# Agent 3: Sentiment Agent
# -----------------------
def sentiment_agent(state: AgentState):
    text = state["question"]
    logger.info("Sentiment Agent: Analyzing sentiment...")
    sentiment = "NEUTRAL"
    try:
        response = comprehend.detect_sentiment(Text=text, LanguageCode="en")
        sentiment = response.get("Sentiment", "NEUTRAL")
        logger.info("Sentiment Agent: Detected '%s'", sentiment)
    except Exception as exc:  # pragma: no cover - network/AWS path
        logger.exception("Sentiment Agent Error: %s", exc)
        sentiment = "NEUTRAL"

    return {"sentiment": sentiment}

# -----------------------
# Agent 4: Join Node
# -----------------------
def join_results(state: AgentState):
    """Synchronizes after KB and Sentiment complete."""
    logger.info("Join Node: Both KB and Sentiment agents finished.")
    return state

# -----------------------
# Agent 5: LLM Final Answer Generator  (with guardrails)
# -----------------------
def _converse(**kwargs):
    """Single entry point for the generator's Bedrock call (replaced in tests)."""
    return bedrock_runtime.converse(**kwargs)


def generate_final_answer(state: AgentState):
    logger.info("Final Generator: Synthesizing final response with LLM...")

    # Confidence floor: don't let the LLM improvise when the KB has nothing useful
    if not state["kb_answer"] or state["kb_answer"] in _NO_KB_SENTINELS:
        logger.info("Final Generator: no usable KB answer — skipping LLM, escalating.")
        return {"final_answer": NO_KB_ANSWER}

    # Fail closed: never call the model without the guardrail that checks its output
    if not GUARDRAIL_ID or not GUARDRAIL_VERSION:
        logger.error("Final Generator: GUARDRAIL_ID / GUARDRAIL_VERSION not configured; refusing to answer.")
        return {"final_answer": FALLBACK_ANSWER}

    user_text = (
        f"Customer Question: {state['question']}\n"
        f"Detected Sentiment: {state['sentiment']}\n"
        f"FAQ Answer: {state['kb_answer']}\n\n"
        "Write a polite, professional response using only the FAQ Answer above."
    )
    # Tag the grounding source and the query so the contextual grounding check
    # actually evaluates the answer against the KB text (plain text is not checked).
    messages = [{
        "role": "user",
        "content": [
            {"guardContent": {"text": {"text": state["kb_answer"], "qualifiers": ["grounding_source"]}}},
            {"guardContent": {"text": {"text": state["question"], "qualifiers": ["query"]}}},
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
        logger.exception("LLM Error: %s", exc)
        return {"final_answer": FALLBACK_ANSWER}

    # Converse reports a guardrail intervention explicitly; its blocked-output text is
    # not an answer, so never return it as one.
    if response.get("stopReason") == "guardrail_intervened":
        logger.warning("Final Generator: guardrail intervened; returning fallback.")
        return {"final_answer": FALLBACK_ANSWER}

    blocks = response.get("output", {}).get("message", {}).get("content", [])
    text = "".join(block.get("text", "") for block in blocks).strip()
    if not text:
        logger.warning("Final Generator: empty model output; returning fallback.")
        return {"final_answer": FALLBACK_ANSWER}

    logger.info("Final Generator: Response generated (%s chars).", len(text))
    return {"final_answer": text}


# -----------------------
# Agent 6: Human Escalation (A2I) + Feedback Loop
# -----------------------
def human_agent(state: AgentState):
    logger.info("Human Agent: Escalating to A2I...")
    loop_name = f"loop-{int(time.time())}"
    final_answer = (
        "Your question has been escalated to our human review team. "
        "The answer will be automatically added to our knowledge base once reviewed."
    )
    try:
        a2i.start_human_loop(
            HumanLoopName=loop_name,
            FlowDefinitionArn=FLOW_ARN,
            HumanLoopInput={"InputContent": json.dumps({
                "question": state["question"],
                "faq_suggestion": state["kb_answer"],
            })},
        )
        logger.info("Escalation started → loop: %s", loop_name)
    except Exception as exc:  # pragma: no cover - network/AWS path
        logger.exception("Human Agent Error: %s", exc)
        loop_name = ""

    return {"final_answer": final_answer, "loop_name": loop_name}


# -----------------------
# Router: Confidence-based Branching
# -----------------------
def confidence_router(state: AgentState):
    score = state.get("confidence", 0.0)
    logger.info("Router: Checking confidence = %.2f", score)
    if score >= KB_CONFIDENCE_THRESHOLD:
        logger.info("Router: High confidence → route to LLM response")
        return "generator"
    logger.info("Router: Low confidence → escalate to human review")
    return "human"

# -----------------------
# Build LangGraph
# -----------------------
graph = StateGraph(AgentState)

graph.add_node("supervisor", supervisor_router)
graph.add_node("kb", knowledge_agent)
graph.add_node("sentiment", sentiment_agent)
graph.add_node("join_results", join_results)
graph.add_node("generator", generate_final_answer)
graph.add_node("human", human_agent)

graph.set_entry_point("supervisor")
graph.add_edge("supervisor", "kb")
graph.add_edge("supervisor", "sentiment")
graph.add_edge("kb", "join_results")
graph.add_edge("sentiment", "join_results")
graph.add_conditional_edges("join_results", confidence_router, {
    "generator": "generator",
    "human": "human",
})
graph.add_edge("generator", END)
graph.add_edge("human", END)

app = graph.compile()

