import logging
import time

import boto3
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import Response
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Histogram, generate_latest
from pydantic import BaseModel

from app.config import _clear_empty_aws_profile_env, settings
from app.main import app as graph_app

_clear_empty_aws_profile_env()

logger = logging.getLogger("app.api")

api = FastAPI(
    title=settings.api_title,
    description="Customer support agent API for a production-quality support workflow.",
    version="1.0.0",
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
    status_code = str(response.status_code)
    labels = {"method": request.method, "path": request.url.path, "status_code": status_code}
    http_requests_total.labels(**labels).inc()
    http_request_duration_seconds.labels(**labels).observe(duration)
    return response

aws_profile = settings.aws_profile
if isinstance(aws_profile, str):
    aws_profile = aws_profile.strip() or None

session_kwargs = {"region_name": settings.region}
if aws_profile:
    session_kwargs["profile_name"] = aws_profile

_session = boto3.Session(**session_kwargs)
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
            modelId="us.amazon.nova-pro-v1:0",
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


class AskRequest(BaseModel):
    question: str


class AskResponse(BaseModel):
    answer: str
    confidence: float
    escalated: bool


@api.get("/")
def root():
    return {
        "service": settings.api_title,
        "status": "ok",
        "region": settings.region,
    }


@api.get("/metrics")
def metrics():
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
    try:
        in_domain = _is_in_domain(req.question)
    except DomainCheckError as exc:
        logger.error("Domain gate unavailable: %s", exc)
        raise HTTPException(status_code=503, detail="Request could not be checked; please retry.")

    if not in_domain:
        return AskResponse(answer=OFF_TOPIC_MSG, confidence=0.0, escalated=False)

    result = graph_app.invoke({"question": req.question})
    escalated = result.get("confidence", 1.0) < settings.kb_confidence_threshold
    return AskResponse(
        answer=result.get("final_answer", ""),
        confidence=result.get("confidence", 0.0),
        escalated=escalated,
    )
