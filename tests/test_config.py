import os

from app.config import Settings


def test_settings_loads_from_environment(monkeypatch):
    monkeypatch.setenv("AWS_REGION", "eu-central-1")
    monkeypatch.setenv("AWS_PROFILE", "sandbox-profile")
    monkeypatch.setenv("KNOWLEDGE_BASE_ID", "kb-test-123")
    monkeypatch.setenv("DATA_SOURCE_ID", "ds-test-123")
    monkeypatch.setenv("DATA_BUCKET", "data-bucket-test")
    monkeypatch.setenv("FEEDBACK_BUCKET", "feedback-bucket-test")
    monkeypatch.setenv("FLOW_ARN", "arn:aws:sagemaker:eu-west-1:123456789012:flow-definition/test-flow")
    monkeypatch.setenv("GUARDRAIL_ID", "guardrail-test-123")
    monkeypatch.setenv("GUARDRAIL_VERSION", "4")
    monkeypatch.setenv("KB_NUM_RESULTS", "7")
    monkeypatch.setenv("KB_CONFIDENCE_THRESHOLD", "0.8")

    settings = Settings()

    assert settings.region == "eu-central-1"
    assert settings.aws_profile == "sandbox-profile"
    assert settings.knowledge_base_id == "kb-test-123"
    assert settings.data_source_id == "ds-test-123"
    assert settings.data_bucket == "data-bucket-test"
    assert settings.feedback_bucket == "feedback-bucket-test"
    assert settings.flow_arn == "arn:aws:sagemaker:eu-west-1:123456789012:flow-definition/test-flow"
    assert settings.guardrail_id == "guardrail-test-123"
    assert settings.guardrail_version == "4"
    assert settings.kb_num_results == 7
    assert settings.kb_confidence_threshold == 0.8


def test_blank_aws_profile_is_treated_as_none(monkeypatch):
    monkeypatch.setenv("AWS_PROFILE", "   ")

    settings = Settings()

    assert settings.aws_profile is None
