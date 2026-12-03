import hmac
import logging
import re
import threading
import time
import uuid
from typing import Optional

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.responses import Response
from langgraph.types import Command
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Histogram, generate_latest
from pydantic import BaseModel, Field

from app import human_review, metrics
from app.aws import session as _session
from app.config import settings
from app.main import app as graph_app

logger = logging.getLogger("app.api")

api = FastAPI(
    title=settings.api_title,
    description="Customer support agent API for a production-quality support workflow.",
    version="1.1.0",
)

http_requests_total = Counter(
    "http_requests_total",
    "Total HTTP requests processed by the API",
    labelnames=("method", "path", "status_code"),
)
http_request_duration_seconds = Histogram(
    "http_request_duration_seconds",
    "HTTP request latency in seconds",
    labelnames=("method", "path", "status_code"),
)


@api.middleware("http")
async def metrics_middleware(request: Request, call_next):
    start = time.perf_counter()
    response = await call_next(request)
    duration = time.perf_counter() - start
    # Label by the route template ("/tickets/{ticket_id}"), never the raw URL: raw paths
    # would create one time series per ticket id (or per probed URL) without bound.
    route = request.scope.get("route")
    path = getattr(route, "path", "unmatched")
    labels = {"method": request.method, "path": path, "status_code": str(response.status_code)}
    http_requests_total.labels(**labels).inc()
    http_request_duration_seconds.labels(**labels).observe(duration)
    return response


_bedrock = _session.client("bedrock-runtime")

OFF_TOPIC_MSG = (
    f"I can only answer questions about {settings.platform_name}, investing, trading, "
    "or financial markets. Please ask a relevant question."
)

_DOMAIN_SYSTEM = (
    f"You are a domain classifier for a financial trading platform called {settings.platform_name}. "
    "Decide if the user question is related to: investing, trading, financial markets, "
    f"stock exchanges, {settings.platform_name} platform features, portfolio management, trading accounts, "
    "fees, or banking investment services. "
    "Reply with exactly one word: YES if related, NO if not."
)


class DomainCheckError(Exception):
    """Raised when the domain classifier fails or returns an unusable verdict."""


def _is_in_domain(question: str) -> bool:
    """Returns True if the question is in scope, False if not.

    Raises DomainCheckError when no usable verdict is available. The caller must
    not treat that as in-scope: the gate fails closed.
    """
    try:
        response = _bedrock.converse(
            modelId=settings.llm_model_id,
            system=[{"text": _DOMAIN_SYSTEM}],
            messages=[{"role": "user", "content": [{"text": question}]}],
            inferenceConfig={"maxTokens": 5, "temperature": 0},
        )
        verdict = response["output"]["message"]["content"][0]["text"].strip().upper()
    except Exception as exc:
        raise DomainCheckError(f"classifier call failed: {exc}") from exc

    logger.info("Domain check: '%s' -> %s", question[:60], verdict)
    if verdict.startswith("YES"):
        return True
    if verdict.startswith("NO"):
        return False
    raise DomainCheckError(f"unexpected classifier verdict: {verdict!r}")


# --------------------------------------------------------------------------
# Models
# --------------------------------------------------------------------------

class AskRequest(BaseModel):
    question: str = Field(min_length=1, max_length=1000)


class AskResponse(BaseModel):
    answer: str
    confidence: float
    escalated: bool
    # answered | pending_human_review | escalation_failed | off_topic
    status: str = "answered"
    # Present when status is pending_human_review: poll GET /tickets/{ticket_id}.
    ticket_id: Optional[str] = None
    # FAQ document the answer was grounded in (when status is answered).
    source: Optional[str] = None


class TicketResponse(BaseModel):
    ticket_id: str
    # pending_human_review | answered | failed
    status: str
    answer: Optional[str] = None


class ReviewAnswerRequest(BaseModel):
    answer: str = Field(min_length=1, max_length=4000)


class ReviewSubmittedResponse(BaseModel):
    ticket_id: str
    status: str = "review_submitted"
    # False when the answer was stored but the knowledge-base update could not be started.
    kb_update_triggered: bool


class PendingReview(BaseModel):
    ticket_id: Optional[str] = None
    question: Optional[str] = None
    faq_suggestion: Optional[str] = None
    confidence: Optional[float] = None
    priority: Optional[str] = None
    created_at: Optional[str] = None


# --------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------

_TICKET_ID_RE = re.compile(r"^[0-9a-f]{32}$")

# Resuming is a read-modify-write on the checkpoint. Serialise it so two clients
# polling the same ticket cannot resume the graph twice.
_resume_lock = threading.Lock()


def _thread_config(ticket_id: str) -> dict:
    return {"configurable": {"thread_id": ticket_id}}


def _forget_thread(ticket_id: str) -> None:
    """Drop the checkpoint of a request that finished without needing a human.

    Only escalated tickets must stay resumable; keeping every request would grow
    the checkpoint store without bound.
    """
    saver = getattr(graph_app, "checkpointer", None)
    if saver is None or not hasattr(saver, "delete_thread"):
        return
    try:
        saver.delete_thread(ticket_id)
    except Exception:
        logger.warning("Could not delete checkpoint for %s", ticket_id, exc_info=True)


# --------------------------------------------------------------------------
# Endpoints
# --------------------------------------------------------------------------

@api.get("/")
def root():
    return {
        "service": settings.api_title,
        "status": "ok",
        "region": settings.region,
    }


@api.get("/metrics")
def metrics_endpoint():
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)


@api.get("/health")
def health():
    return {"status": "ok", "service": settings.api_title}


@api.get("/healthz")
def healthz():
    return {"status": "ok", "service": settings.api_title}


@api.get("/ready")
def ready():
    return {"status": "ready", "service": settings.api_title}


@api.post("/ask", response_model=AskResponse)
def ask(req: AskRequest):
    question = req.question.strip()
    if not question:
        raise HTTPException(status_code=422, detail="question must not be blank")

    try:
        in_domain = _is_in_domain(question)
    except DomainCheckError as exc:
        logger.error("Domain gate unavailable: %s", exc)
        raise HTTPException(status_code=503, detail="Request could not be checked; please retry.")

    if not in_domain:
        metrics.AGENT_OUTCOMES.labels("off_topic").inc()
        return AskResponse(answer=OFF_TOPIC_MSG, confidence=0.0, escalated=False, status="off_topic")

    ticket_id = uuid.uuid4().hex
    config = _thread_config(ticket_id)
    graph_app.invoke({"question": question, "ticket_id": ticket_id}, config)

    # Read the outcome from the checkpoint instead of invoke()'s return value: it is
    # the same for finished and paused runs and does not depend on the LangGraph version.
    snapshot = graph_app.get_state(config)
    values = snapshot.values or {}
    paused = bool(snapshot.next)

    if paused:
        status = "pending_human_review"
    else:
        status = "escalation_failed" if values.get("outcome") == "escalation_failed" else "answered"
        _forget_thread(ticket_id)

    metrics.AGENT_OUTCOMES.labels(status).inc()
    return AskResponse(
        answer=values.get("final_answer", ""),
        confidence=float(values.get("confidence", 0.0)),
        escalated=paused,
        status=status,
        ticket_id=ticket_id if paused else None,
        source=(values.get("kb_source") or None) if status == "answered" else None,
    )


@api.get("/tickets/{ticket_id}", response_model=TicketResponse)
def get_ticket(ticket_id: str):
    """Status of an escalated question; resumes the paused workflow once reviewed.

    The first call after the reviewer submits finds the result in A2I/S3, resumes
    the graph with the reviewer's answer and returns it. Later calls return the same
    answer from the checkpoint.
    """
    if not _TICKET_ID_RE.match(ticket_id):
        raise HTTPException(status_code=404, detail="Ticket not found")

    config = _thread_config(ticket_id)
    snapshot = graph_app.get_state(config)
    values = snapshot.values or {}
    if not values:
        raise HTTPException(status_code=404, detail="Ticket not found")

    if not snapshot.next:  # already resumed and finished
        return TicketResponse(ticket_id=ticket_id, status="answered", answer=values.get("final_answer"))

    status, answer = human_review.fetch_completed_answer(values.get("loop_name", ""))
    if status == human_review.PENDING:
        return TicketResponse(ticket_id=ticket_id, status="pending_human_review")
    if status == human_review.FAILED:
        return TicketResponse(
            ticket_id=ticket_id,
            status="failed",
            answer="The review could not be completed. Please contact our support team directly.",
        )
    if status != human_review.COMPLETED:
        raise HTTPException(status_code=503, detail="Could not check the review status; please retry.")

    with _resume_lock:
        snapshot = graph_app.get_state(config)
        if snapshot.next:  # still paused, so this request is the first to resume it
            graph_app.invoke(Command(resume=answer), config)
            metrics.TICKETS_RESUMED.inc()
            snapshot = graph_app.get_state(config)

    final = (snapshot.values or {}).get("final_answer") or answer
    return TicketResponse(ticket_id=ticket_id, status="answered", answer=final)


# --------------------------------------------------------------------------
# Reviewer endpoints (REVIEW_BACKEND=s3)
# --------------------------------------------------------------------------

def _require_reviewer(x_reviewer_token: Optional[str] = Header(default=None)) -> None:
    """Reviewers authenticate with the shared REVIEWER_TOKEN; unset disables the endpoints."""
    expected = settings.reviewer_token
    if not expected:
        raise HTTPException(status_code=503, detail="Reviewer endpoints are disabled: REVIEWER_TOKEN is not set.")
    if not x_reviewer_token or not hmac.compare_digest(x_reviewer_token, expected):
        raise HTTPException(status_code=401, detail="Invalid reviewer token.")


def _require_s3_backend() -> None:
    if human_review.REVIEW_BACKEND != "s3":
        raise HTTPException(status_code=400, detail="Reviews are handled by SageMaker A2I (REVIEW_BACKEND=a2i).")


@api.get("/reviews/pending", response_model=list[PendingReview], dependencies=[Depends(_require_reviewer)])
def pending_reviews():
    """Escalated questions waiting for a human answer (high priority first)."""
    _require_s3_backend()
    try:
        return human_review.list_pending()
    except Exception:
        logger.exception("Could not list pending reviews")
        raise HTTPException(status_code=503, detail="Could not list pending reviews; please retry.")


@api.post(
    "/tickets/{ticket_id}/answer",
    response_model=ReviewSubmittedResponse,
    dependencies=[Depends(_require_reviewer)],
)
def answer_ticket(ticket_id: str, body: ReviewAnswerRequest):
    """A reviewer's answer to an escalated question.

    The answer is stored, the feedback Lambda adds it to the knowledge base, and the
    next ``GET /tickets/{ticket_id}`` resumes the paused workflow with it.
    """
    _require_s3_backend()
    if not _TICKET_ID_RE.match(ticket_id):
        raise HTTPException(status_code=404, detail="Ticket not found")

    snapshot = graph_app.get_state(_thread_config(ticket_id))
    if not (snapshot.values or {}):
        raise HTTPException(status_code=404, detail="Ticket not found")
    if not snapshot.next:
        raise HTTPException(status_code=409, detail="This ticket is not waiting for a review.")

    loop_name = (snapshot.values or {}).get("loop_name") or f"ticket-{ticket_id}"
    try:
        triggered = human_review.submit_answer(loop_name, body.answer)
    except human_review.ReviewNotFound:
        raise HTTPException(status_code=404, detail="No pending review for this ticket.")
    except human_review.AlreadyAnswered:
        raise HTTPException(status_code=409, detail="This ticket has already been answered.")
    except Exception:
        logger.exception("Could not store the review answer for %s", ticket_id)
        raise HTTPException(status_code=503, detail="Could not store the answer; please retry.")

    return ReviewSubmittedResponse(ticket_id=ticket_id, kb_update_triggered=triggered)
