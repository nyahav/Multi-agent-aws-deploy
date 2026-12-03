import os
from dataclasses import dataclass
from typing import Optional


def _normalize_optional_str(value: Optional[str]) -> Optional[str]:
    if value is None:
        return None
    value = value.strip()
    return value or None


def _clear_empty_aws_profile_env() -> None:
    for name in ("AWS_PROFILE", "AWS_DEFAULT_PROFILE"):
        value = os.getenv(name)
        if value is not None and not value.strip():
            os.environ.pop(name, None)


def _get_int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, str(default)))
    except (TypeError, ValueError):
        return default


def _get_float(name: str, default: float) -> float:
    try:
        return float(os.getenv(name, str(default)))
    except (TypeError, ValueError):
        return default


def _review_backend() -> str:
    """REVIEW_BACKEND: "s3" (default) or "a2i". Anything else falls back to "s3"."""
    value = os.getenv("REVIEW_BACKEND", "s3").strip().lower()
    return value if value in ("s3", "a2i") else "s3"


@dataclass(frozen=True)
class Settings:
    region: str
    aws_profile: Optional[str]
    api_title: str
    knowledge_base_id: str
    data_source_id: str
    data_bucket: str
    feedback_bucket: str
    flow_arn: str
    guardrail_id: str
    guardrail_version: str
    llm_model_id: str
    kb_num_results: int
    kb_confidence_threshold: float
    platform_name: str
    kb_max_retrieval_attempts: int
    negative_sentiment_margin: float
    checkpoint_backend: str
    checkpoint_path: str
    review_backend: str
    reviewer_token: str
    review_lambda_name: str

    @classmethod
    def from_env(cls) -> "Settings":
        _clear_empty_aws_profile_env()
        return cls(
            region=os.getenv("AWS_REGION") or os.getenv("REGION", "eu-west-1"),
            aws_profile=_normalize_optional_str(os.getenv("AWS_PROFILE")),
            api_title=os.getenv("API_TITLE", "Multi-Agent Customer Support API"),
            knowledge_base_id=os.getenv("KNOWLEDGE_BASE_ID", ""),
            data_source_id=os.getenv("DATA_SOURCE_ID", ""),
            data_bucket=os.getenv("DATA_BUCKET", ""),
            feedback_bucket=os.getenv("FEEDBACK_BUCKET", ""),
            flow_arn=os.getenv("FLOW_ARN", ""),
            guardrail_id=os.getenv("GUARDRAIL_ID", ""),
            guardrail_version=os.getenv("GUARDRAIL_VERSION", ""),
            llm_model_id=os.getenv("LLM_MODEL_ID", "eu.amazon.nova-pro-v1:0"),
            kb_num_results=_get_int("KB_NUM_RESULTS", 5),
            kb_confidence_threshold=_get_float("KB_CONFIDENCE_THRESHOLD", 0.70),
            platform_name=os.getenv("PLATFORM_NAME", "Example Trade"),
            kb_max_retrieval_attempts=max(1, _get_int("KB_MAX_RETRIEVAL_ATTEMPTS", 2)),
            negative_sentiment_margin=_get_float("NEGATIVE_SENTIMENT_MARGIN", 0.05),
            checkpoint_backend=os.getenv("CHECKPOINT_BACKEND", "memory").strip().lower(),
            checkpoint_path=os.getenv("CHECKPOINT_PATH", "checkpoints.sqlite"),
            review_backend=_review_backend(),
            reviewer_token=os.getenv("REVIEWER_TOKEN", "").strip(),
            review_lambda_name=os.getenv("REVIEW_LAMBDA_NAME", "").strip(),
        )

    def __init__(self, **kwargs):
        _clear_empty_aws_profile_env()
        raw_aws_profile = kwargs.get("aws_profile") if "aws_profile" in kwargs else os.getenv("AWS_PROFILE")
        object.__setattr__(self, "region", kwargs.get("region") or os.getenv("AWS_REGION") or os.getenv("REGION", "eu-west-1"))
        object.__setattr__(self, "aws_profile", _normalize_optional_str(raw_aws_profile))
        object.__setattr__(self, "api_title", kwargs.get("api_title") or os.getenv("API_TITLE", "Multi-Agent Customer Support API"))
        object.__setattr__(self, "knowledge_base_id", kwargs.get("knowledge_base_id") or os.getenv("KNOWLEDGE_BASE_ID", ""))
        object.__setattr__(self, "data_source_id", kwargs.get("data_source_id") or os.getenv("DATA_SOURCE_ID", ""))
        object.__setattr__(self, "data_bucket", kwargs.get("data_bucket") or os.getenv("DATA_BUCKET", ""))
        object.__setattr__(self, "feedback_bucket", kwargs.get("feedback_bucket") or os.getenv("FEEDBACK_BUCKET", ""))
        object.__setattr__(self, "flow_arn", kwargs.get("flow_arn") or os.getenv("FLOW_ARN", ""))
        object.__setattr__(self, "guardrail_id", kwargs.get("guardrail_id") or os.getenv("GUARDRAIL_ID", ""))
        object.__setattr__(self, "guardrail_version", kwargs.get("guardrail_version") or os.getenv("GUARDRAIL_VERSION", ""))
        object.__setattr__(self, "llm_model_id", kwargs.get("llm_model_id") or os.getenv("LLM_MODEL_ID", "eu.amazon.nova-pro-v1:0"))
        object.__setattr__(self, "kb_num_results", kwargs.get("kb_num_results") or _get_int("KB_NUM_RESULTS", 5))
        object.__setattr__(self, "kb_confidence_threshold", kwargs.get("kb_confidence_threshold") or _get_float("KB_CONFIDENCE_THRESHOLD", 0.70))
        object.__setattr__(self, "platform_name", kwargs.get("platform_name") or os.getenv("PLATFORM_NAME", "Example Trade"))
        # The values below may legitimately be 0, so test for presence instead of truthiness.
        attempts = kwargs["kb_max_retrieval_attempts"] if "kb_max_retrieval_attempts" in kwargs else _get_int("KB_MAX_RETRIEVAL_ATTEMPTS", 2)
        object.__setattr__(self, "kb_max_retrieval_attempts", max(1, attempts))
        margin = kwargs["negative_sentiment_margin"] if "negative_sentiment_margin" in kwargs else _get_float("NEGATIVE_SENTIMENT_MARGIN", 0.05)
        object.__setattr__(self, "negative_sentiment_margin", margin)
        object.__setattr__(self, "checkpoint_backend", (kwargs.get("checkpoint_backend") or os.getenv("CHECKPOINT_BACKEND", "memory")).strip().lower())
        object.__setattr__(self, "checkpoint_path", kwargs.get("checkpoint_path") or os.getenv("CHECKPOINT_PATH", "checkpoints.sqlite"))
        object.__setattr__(self, "review_backend", (kwargs.get("review_backend") or _review_backend()).strip().lower())
        object.__setattr__(self, "reviewer_token", kwargs.get("reviewer_token") or os.getenv("REVIEWER_TOKEN", "").strip())
        object.__setattr__(self, "review_lambda_name", kwargs.get("review_lambda_name") or os.getenv("REVIEW_LAMBDA_NAME", "").strip())


settings = Settings.from_env()
