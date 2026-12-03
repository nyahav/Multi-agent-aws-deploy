# Local Development Guide

This guide covers the local, production-minded workflow for the project before Kubernetes or cloud deployment is introduced.

## 1. Prerequisites

- Python 3.11+
- pip
- A configured AWS profile if you want to run the AWS-backed parts locally
- Optional: Docker for future container validation

## 2. Create environment variables

Copy the sample file and adjust values for your local environment:

```bash
cp .env.example .env
```

At minimum, fill in values used by the AWS services and Bedrock resources.

## 3. Install project dependencies

```bash
python -m pip install -r requirements-dev.txt
```

## 4. Run local validation checks

The offline suite uses fakes for Bedrock, Comprehend, S3, Lambda and A2I, so it needs no AWS access. It
covers the routing policy, corrective retrieval, the pause and resume of human review, the
ticket API and the evaluation metrics:

```bash
python -m pytest tests -q
```

`tests/test_guardrails.py` and `tests/test_feedback_loop.py` also contain live AWS checks; they
are skipped unless `RUN_LIVE_AWS=1` is set (and the AWS environment from `.env.example`).

To measure retrieval quality against a deployed Knowledge Base (needs AWS), see
[EVALUATION.md](EVALUATION.md):

```bash
python evaluation/run_eval.py --limit 20
```

## 5. Start the FastAPI app locally

```bash
python -m uvicorn app.api:api --host 0.0.0.0 --port 8080 --reload
```

Then test the service:

```bash
curl http://localhost:8080/health
curl http://localhost:8080/ready
```

Expected:

```json
{"status":"ok"}
```

## 6. Local API smoke test

```bash
curl -s -X POST http://localhost:8080/ask \
  -H "Content-Type: application/json" \
  -d '{"question":"What is Example Trade?"}'
```

This is a smoke test for the application flow. It may still require a valid AWS profile and Bedrock permissions if the app is calling AWS services.

## 7. Failure mode checks to document during Phase 1

The following scenarios should be reproduced locally and tracked in your engineering notes:

1. Missing environment variables
   - Remove or unset one required variable from `.env`
   - Confirm the app fails clearly and predictably

2. Invalid AWS profile
   - Set an unknown `AWS_PROFILE`
   - Confirm the error is surfaced as an auth/config issue, not a silent fallback

3. Missing dependency installation
   - Run the project without installing `requirements.txt`
   - Confirm import errors are visible and traceable

4. Invalid or empty Bedrock resource IDs
   - Set blank `KNOWLEDGE_BASE_ID` or `FLOW_ARN`
   - Confirm the app surfaces a clear runtime error path

5. Health endpoint validation
   - Confirm `/health`, `/healthz`, and `/ready` remain stable during startup

## 8. Production mindset for this phase

The goal at this point is not to claim full cloud-native maturity. The goal is to ensure:

- local startup is stable,
- config is explicit,
- health checks are available,
- and the app can be debugged without hidden assumptions.

Once these are in place, we can move safely into Kubernetes packaging and observability.
