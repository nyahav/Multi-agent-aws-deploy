"""Reads the outcome of a SageMaker A2I human review.

The workflow starts a human loop when it escalates a question (see
``escalate_to_human`` in app/main.py). When the reviewer submits, A2I writes the
result to S3. This module looks that result up so a paused ticket can be resumed.

IAM needed by the service role: ``sagemaker:DescribeHumanLoop`` and
``s3:GetObject`` on the feedback bucket.
"""

import json
import logging
from typing import Optional, Tuple

from app.aws import session

logger = logging.getLogger("app.human_review")

# Returned as the first element of fetch_completed_answer().
PENDING = "pending"
COMPLETED = "completed"
FAILED = "failed"
ERROR = "error"  # the lookup itself failed; the caller may retry

_a2i = session.client("sagemaker-a2i-runtime")
_s3 = session.client("s3")


def _split_s3_uri(uri: str) -> Tuple[str, str]:
    bucket, key = uri.replace("s3://", "", 1).split("/", 1)
    return bucket, key


def fetch_completed_answer(loop_name: str) -> Tuple[str, Optional[str]]:
    """Return ``(status, answer)`` for a human loop.

    status is one of PENDING, COMPLETED (answer is the reviewer's text), FAILED
    (the loop failed or was stopped) or ERROR (could not be determined).
    """
    try:
        loop = _a2i.describe_human_loop(HumanLoopName=loop_name)
        loop_status = loop.get("HumanLoopStatus")

        if loop_status in ("InProgress", "Stopping"):
            return PENDING, None
        if loop_status != "Completed":
            logger.warning("Human loop %s ended as %s", loop_name, loop_status)
            return FAILED, None

        bucket, key = _split_s3_uri(loop["HumanLoopOutput"]["OutputS3Uri"])
        payload = json.loads(_s3.get_object(Bucket=bucket, Key=key)["Body"].read())
        answer = payload["humanAnswers"][0]["answerContent"]["human_response"]
        answer = str(answer).strip()
        if not answer:
            logger.warning("Human loop %s completed with an empty answer", loop_name)
            return FAILED, None
        return COMPLETED, answer
    except Exception:
        logger.exception("Could not read the result of human loop %s", loop_name)
        return ERROR, None
