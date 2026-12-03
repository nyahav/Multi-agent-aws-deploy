"""Human review of escalated questions: where the question waits and where the answer is read.

Two backends, chosen with ``REVIEW_BACKEND``:

``s3`` (default)
    The pending question is written to the feedback bucket under ``reviews/pending/``.
    A reviewer answers through ``POST /tickets/{id}/answer``, which stores the answer
    under ``reviews/answers/`` in the same JSON shape SageMaker A2I produces and invokes
    the feedback Lambda, so the answer is added to the knowledge base. No SageMaker
    resources are needed.

``a2i``
    The original SageMaker A2I human loop. Amazon A2I no longer accepts new AWS
    customers, so this only works in accounts that already use it.

In both cases ``fetch_completed_answer`` is what a paused ticket polls to find out
whether the review is done.

IAM needed by the service role: ``s3:GetObject``/``PutObject``/``ListBucket`` on the feedback
bucket and, for the ``s3`` backend, ``lambda:InvokeFunction`` on the feedback Lambda; for
``a2i``, ``sagemaker:DescribeHumanLoop``.
"""

import json
import logging
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from botocore.exceptions import ClientError

from app.aws import session
from app.config import settings

logger = logging.getLogger("app.human_review")

# Returned as the first element of fetch_completed_answer().
PENDING = "pending"
COMPLETED = "completed"
FAILED = "failed"
ERROR = "error"  # the lookup itself failed; the caller may retry

REVIEW_BACKEND = settings.review_backend  # "s3" or "a2i"; read at call time so tests can switch it

PENDING_PREFIX = "reviews/pending/"
ANSWER_PREFIX = "reviews/answers/"

_a2i = session.client("sagemaker-a2i-runtime")
_s3 = session.client("s3")
_lambda = session.client("lambda")


class ReviewNotFound(Exception):
    """No pending review exists for this ticket."""


class AlreadyAnswered(Exception):
    """The review has already been answered."""


def _split_s3_uri(uri: str) -> Tuple[str, str]:
    bucket, key = uri.replace("s3://", "", 1).split("/", 1)
    return bucket, key


def _is_missing(exc: ClientError) -> bool:
    return exc.response.get("Error", {}).get("Code") in ("NoSuchKey", "404", "NotFound")


def _get_json(key: str) -> Optional[Dict[str, Any]]:
    """Read a JSON object from the feedback bucket; None when it does not exist."""
    try:
        body = _s3.get_object(Bucket=settings.feedback_bucket, Key=key)["Body"].read()
    except ClientError as exc:
        if _is_missing(exc):
            return None
        raise
    return json.loads(body)


def _answer_text(payload: Dict[str, Any]) -> str:
    return str(payload["humanAnswers"][0]["answerContent"]["human_response"]).strip()


# --------------------------------------------------------------------------
# s3 backend
# --------------------------------------------------------------------------

def open_review(loop_name: str, review_input: Dict[str, Any]) -> None:
    """Record a pending review (s3 backend). Raises on failure so the caller can escalate_failed."""
    record = {
        "loopName": loop_name,
        "createdAt": datetime.now(timezone.utc).isoformat(),
        "inputContent": review_input,
    }
    _s3.put_object(
        Bucket=settings.feedback_bucket,
        Key=f"{PENDING_PREFIX}{loop_name}.json",
        Body=json.dumps(record).encode(),
        ContentType="application/json",
    )


def list_pending(limit: int = 50) -> List[Dict[str, Any]]:
    """Pending reviews that have no answer yet, oldest first."""
    listing = _s3.list_objects_v2(
        Bucket=settings.feedback_bucket, Prefix=PENDING_PREFIX, MaxKeys=limit
    )
    pending = []
    for item in listing.get("Contents", []):
        record = _get_json(item["Key"])
        if record is None:
            continue
        loop_name = record["loopName"]
        if _get_json(f"{ANSWER_PREFIX}{loop_name}.json") is not None:
            continue
        review = record["inputContent"]
        pending.append({
            "ticket_id": review.get("ticket_id"),
            "question": review.get("question"),
            "faq_suggestion": review.get("faq_suggestion"),
            "confidence": review.get("confidence"),
            "priority": review.get("priority"),
            "created_at": record.get("createdAt"),
        })
    # High priority first, then oldest first.
    pending.sort(key=lambda r: (r["priority"] != "high", r["created_at"] or ""))
    return pending


def submit_answer(loop_name: str, answer: str) -> bool:
    """Store the reviewer's answer and trigger the knowledge-base update.

    Returns True when the feedback Lambda was invoked. The answer is stored either way,
    so a failed invocation does not lose the review; it only delays the KB update.
    Raises ReviewNotFound or AlreadyAnswered.
    """
    pending = _get_json(f"{PENDING_PREFIX}{loop_name}.json")
    if pending is None:
        raise ReviewNotFound(loop_name)
    answer_key = f"{ANSWER_PREFIX}{loop_name}.json"
    if _get_json(answer_key) is not None:
        raise AlreadyAnswered(loop_name)

    # Same shape as an A2I output file, so the feedback Lambda needs no special case.
    output = {
        "humanLoopName": loop_name,
        "inputContent": pending["inputContent"],
        "humanAnswers": [{"answerContent": {"human_response": answer.strip()}}],
    }
    _s3.put_object(
        Bucket=settings.feedback_bucket,
        Key=answer_key,
        Body=json.dumps(output).encode(),
        ContentType="application/json",
    )
    return _notify_feedback_lambda(loop_name, answer_key)


def _notify_feedback_lambda(loop_name: str, answer_key: str) -> bool:
    function_name = settings.review_lambda_name
    if not function_name:
        logger.warning("REVIEW_LAMBDA_NAME is not set; the answer will not reach the knowledge base")
        return False
    event = {  # the same fields the A2I EventBridge rule would deliver
        "detail": {
            "humanLoopName": loop_name,
            "humanLoopStatus": "Completed",
            "humanLoopOutput": {"outputS3Uri": f"s3://{settings.feedback_bucket}/{answer_key}"},
        }
    }
    try:
        _lambda.invoke(
            FunctionName=function_name,
            InvocationType="Event",
            Payload=json.dumps(event).encode(),
        )
        return True
    except Exception:
        logger.exception("Could not invoke feedback Lambda %s for %s", function_name, loop_name)
        return False


def _fetch_from_s3(loop_name: str) -> Tuple[str, Optional[str]]:
    answer = _get_json(f"{ANSWER_PREFIX}{loop_name}.json")
    if answer is not None:
        text = _answer_text(answer)
        if not text:
            logger.warning("Review %s was answered with empty text", loop_name)
            return FAILED, None
        return COMPLETED, text
    if _get_json(f"{PENDING_PREFIX}{loop_name}.json") is not None:
        return PENDING, None
    logger.warning("No pending review or answer found for %s", loop_name)
    return ERROR, None


# --------------------------------------------------------------------------
# a2i backend
# --------------------------------------------------------------------------

def _fetch_from_a2i(loop_name: str) -> Tuple[str, Optional[str]]:
    loop = _a2i.describe_human_loop(HumanLoopName=loop_name)
    loop_status = loop.get("HumanLoopStatus")

    if loop_status in ("InProgress", "Stopping"):
        return PENDING, None
    if loop_status != "Completed":
        logger.warning("Human loop %s ended as %s", loop_name, loop_status)
        return FAILED, None

    bucket, key = _split_s3_uri(loop["HumanLoopOutput"]["OutputS3Uri"])
    payload = json.loads(_s3.get_object(Bucket=bucket, Key=key)["Body"].read())
    answer = _answer_text(payload)
    if not answer:
        logger.warning("Human loop %s completed with an empty answer", loop_name)
        return FAILED, None
    return COMPLETED, answer


def fetch_completed_answer(loop_name: str) -> Tuple[str, Optional[str]]:
    """Return ``(status, answer)`` for a review.

    status is one of PENDING, COMPLETED (answer is the reviewer's text), FAILED
    (the review failed or was empty) or ERROR (could not be determined).
    """
    try:
        if REVIEW_BACKEND == "s3":
            return _fetch_from_s3(loop_name)
        return _fetch_from_a2i(loop_name)
    except Exception:
        logger.exception("Could not read the result of review %s", loop_name)
        return ERROR, None
