import json
import logging
import time
from typing import TypedDict

import boto3
from langchain_aws import ChatBedrock
from langchain_core.prompts import ChatPromptTemplate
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
comprehend = _session.client("comprehend")
a2i = _session.client("sagemaker-a2i-runtime")

llm = ChatBedrock(
    model_id=settings.llm_model_id,
    region_name=REGION,
    credentials_profile_name=AWS_PROFILE or None,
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
def generate_final_answer(state: AgentState):
    logger.info("Final Generator: Synthesizing final response with LLM...")

    # Confidence floor: don't let the LLM improvise when KB has nothing useful
    if state["kb_answer"] in ("No relevant FAQ found.", "Error retrieving from knowledge base."):
        logger.info("Final Generator: KB answer is empty — skipping LLM to avoid hallucination, escalating.")
        return {"final_answer": (
            "I don't have enough information in our knowledge base to answer this accurately. "
            "I'm escalating your question to our support team for a reliable response."
        )}

    # Hardened prompt: constrain the LLM to the KB source only
    prompt = ChatPromptTemplate.from_messages([
        (
            "system",
            "You are a helpful and empathetic customer support agent. "
            "You MUST base your response ONLY on the FAQ Answer provided below. "
            "Do NOT add information that is not present in the FAQ Answer. "
            "If the FAQ Answer does not fully address the question, say so honestly "
            "and suggest the customer contact the support team directly. "
            "Do NOT speculate, invent details, or answer from general knowledge.",
        ),
        (
            "human",
            "Customer Question: {question}\n"
            "Detected Sentiment: {sentiment}\n"
            "FAQ Answer: {kb_answer}\n\n"
            "Write a polite, professional response using only the FAQ Answer above.",
        ),
    ])
    messages = prompt.format_messages(
        question=state["question"],
        sentiment=state["sentiment"],
        kb_answer=state["kb_answer"],
    )

    final_answer = "[Error generating response]"
    try:
        # Attach guardrail — contextual grounding checks response is grounded in the
        # kb_answer, which is embedded in the conversation messages above
        llm_with_guardrail = llm.bind(
            guardrailConfig={
                "guardrailIdentifier": GUARDRAIL_ID,
                "guardrailVersion": GUARDRAIL_VERSION,
                "trace": "enabled",
            }
        )
        response = llm_with_guardrail.invoke(messages)
        final_answer = response.content

        # Detect if the guardrail blocked the output
        if not final_answer or final_answer.strip() == "":
            logger.warning("Final Generator: Guardrail blocked the response.")
            final_answer = (
                "I wasn't able to generate a reliable answer based on our knowledge base. "
                "Please contact our support team directly for assistance."
            )
        else:
            logger.info("Final Generator: Response generated (%s chars).", len(final_answer))
    except Exception as exc:  # pragma: no cover - network/AWS path
        logger.exception("LLM Error: %s", exc)

    return {"final_answer": final_answer}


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

