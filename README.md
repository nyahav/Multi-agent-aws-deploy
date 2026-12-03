# Multi-Agent Customer Support on AWS and Kubernetes

<p align="center">
  <img src="video/out/highlight-feedback-loop.gif" alt="Self-improving loop: a low-confidence question is escalated to SageMaker A2I, the human answer is written back to the knowledge base, and the same question is then answered automatically" width="900" />
</p>

<p align="center"><strong><a href="https://github.com/user-attachments/assets/7704c157-7519-4056-8d67-584bd62e0a2a">▶ Full 60-second demo</a></strong> · <a href="video/README.md">How the video was built</a></p>

A customer-support service built with **FastAPI**, **LangGraph**, and **AWS managed AI services**. Each question is checked for domain relevance, grounded in a Bedrock knowledge base, scored for confidence, and either answered by an LLM under guardrails or escalated to a human reviewer through **Amazon SageMaker A2I** (or an S3-backed review endpoint). Human answers are written back to the knowledge base, so the same question is answered automatically the next time.

The project also covers the operational side: a Helm chart for Kubernetes, Prometheus metrics with a Grafana dashboard, a Terraform EKS environment (applied and tested once on AWS), and CI quality gates.

## Architecture

```text
POST /ask
   │
   ▼
Domain gate (Bedrock Converse, YES/NO; fails closed)
   │
   ▼
LangGraph workflow
   ├── kb         Bedrock Knowledge Base retrieval      ┐ run in parallel
   ├── sentiment  Amazon Comprehend                     ┘
   └── route      confidence vs threshold, adjusted for sentiment
          ├── confident → generator (Bedrock LLM + Guardrails, answers only from the retrieved FAQ)
          ├── low, attempt left → rewrite the search query (LLM) → retrieve again
          └── still low, or upset customer → escalate: open a human review (S3 record, or A2I),
                 pause the graph (interrupt + checkpoint) and return a ticket
                       ├── GET /tickets/{id} resumes the graph with the reviewer's answer
                       └── Lambda → S3 → KB re-ingestion (self-improving loop)
```

The workflow is a fixed, testable graph rather than autonomous agents; only the domain gate, the
query rewrite and the generator call an LLM. Details, failure modes and limits are in
[docs/AGENT_WORKFLOW.md](docs/AGENT_WORKFLOW.md).

![Architecture diagram](docs/architecture.png)

## Key features

- **Domain gate** rejects off-topic questions before any retrieval runs, and returns 503 instead of guessing if the classifier fails.
- **Confidence-based routing** answers from the knowledge base only when retrieval is strong enough.
- **Corrective retrieval.** A low-scoring question is rewritten once into a cleaner search query and retrieved again, keeping the best result.
- **Sentiment-aware policy.** An upset customer must clear a higher confidence bar and is escalated with high priority instead of waiting for a retry.
- **Grounded generation.** The LLM is constrained to the retrieved FAQ text, Bedrock Guardrails apply content filters and contextual grounding checks, and the service fails closed if the guardrail is missing or intervenes.
- **Resumable human review.** An escalated request pauses the graph and returns a ticket; the reviewer's answer (submitted through a token-protected endpoint) resumes it. Human answers are also written back to the knowledge base through a Lambda.
- **Evaluation harness.** A 105-question golden set and a runner measure retrieval, the confidence threshold and the retry ([docs/EVALUATION.md](docs/EVALUATION.md)).
- **Production-style operations.** Health and readiness endpoints, workflow metrics, a Helm chart, and Kubernetes manifests.

## API

| Endpoint | Purpose |
| :--- | :--- |
| `POST /ask` | `{"question": "..."}` → `answer`, `confidence`, `escalated`, `status`, `ticket_id`, `source` |
| `GET /tickets/{ticket_id}` | State of an escalated question: `pending_human_review`, `answered` or `failed` |
| `GET /reviews/pending` | Reviewer only (`X-Reviewer-Token`): open escalations, high priority first |
| `POST /tickets/{ticket_id}/answer` | Reviewer only: `{"answer": "..."}` stores the answer and updates the knowledge base; the next `GET /tickets/{id}` resumes the workflow |
| `GET /health` · `/ready` · `/metrics` | Probes and Prometheus metrics |

`status` is `answered`, `pending_human_review`, `escalation_failed` or `off_topic`.

## Quick start (local)

Requires Python 3.11+ and AWS credentials for a profile that can access the Bedrock, Comprehend, S3 and Lambda resources.

```bash
python -m venv .venv
source .venv/bin/activate        # Windows: .\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
cp .env.example .env             # then fill in your values
uvicorn app.api:api --host 0.0.0.0 --port 8080
```

Check the service:

```bash
curl http://localhost:8080/health
curl http://localhost:8080/metrics
curl -X POST http://localhost:8080/ask \
  -H "Content-Type: application/json" \
  -d '{"question": "How do I reset my password?"}'
```

See [docs/LOCAL_DEVELOPMENT.md](docs/LOCAL_DEVELOPMENT.md) for the full local workflow.

## Configuration

All settings are read from environment variables (see [`.env.example`](.env.example)).

| Variable | Purpose |
| :--- | :--- |
| `AWS_REGION` / `AWS_PROFILE` | AWS region and optional named profile |
| `PLATFORM_NAME` | Business name used in the domain gate and replies |
| `KNOWLEDGE_BASE_ID`, `DATA_SOURCE_ID`, `DATA_BUCKET` | Bedrock Knowledge Base and its source bucket |
| `FEEDBACK_BUCKET` | Bucket holding pending reviews and reviewer answers |
| `REVIEW_BACKEND` | `s3` (default) or `a2i` (needs `FLOW_ARN`; only for accounts that already have A2I) |
| `REVIEWER_TOKEN` | Shared secret for the reviewer endpoints. Empty disables them |
| `REVIEW_LAMBDA_NAME` | Feedback Lambda invoked after an answer, so it reaches the knowledge base |
| `FLOW_ARN` | A2I flow definition (`REVIEW_BACKEND=a2i` only) |
| `GUARDRAIL_ID`, `GUARDRAIL_VERSION` | Bedrock Guardrail applied to generated answers |
| `LLM_MODEL_ID` | Bedrock model used for answer generation |
| `KB_NUM_RESULTS`, `KB_CONFIDENCE_THRESHOLD` | Retrieval depth and the routing threshold |
| `KB_MAX_RETRIEVAL_ATTEMPTS` | Total retrieval attempts including the rewrite (default 2; 1 disables it) |
| `NEGATIVE_SENTIMENT_MARGIN` | Extra confidence required for NEGATIVE sentiment (default 0.05; 0 disables) |
| `CHECKPOINT_BACKEND`, `CHECKPOINT_PATH` | `memory` (default) or `sqlite`, and the SQLite file |

## Deployment

**Kubernetes (Helm).** The chart in [`helm/multi-agent-langgraph`](helm/multi-agent-langgraph) includes liveness and readiness probes. It deploys a single replica: a paused ticket lives in one pod's checkpoint store, so the chart refuses `replicaCount > 1`. Set `persistence.enabled` with `CHECKPOINT_BACKEND=sqlite` to keep open tickets across restarts, and use `serviceAccount.annotations` for an IRSA role.

```bash
helm lint helm/multi-agent-langgraph
helm install multi-agent-langgraph ./helm/multi-agent-langgraph --namespace default --create-namespace
```

**AWS EKS (Terraform).** [`terraform/`](terraform/README.md) contains a minimal dev/test environment: a VPC with public and private subnets, a managed EKS cluster with IRSA, a managed node group, and remote state in S3 with DynamoDB locking.

## Observability

- `/metrics` exposes Prometheus metrics: request count and latency by method, route template and status, plus workflow metrics (`agent_outcomes_total`, `query_rewrites_total`, `human_escalations_total`, `tickets_resumed_total`).
- [`monitoring/app-servicemonitor.yaml`](monitoring/app-servicemonitor.yaml) configures scraping.
- [`monitoring/multi-agent-langgraph-dashboard.json`](monitoring/multi-agent-langgraph-dashboard.json) provides a Grafana dashboard for request rate, latency, error rate, and resource usage.

## Testing and CI

```bash
pip install -r requirements-dev.txt
python -m pytest tests -q
```

The offline suite uses fakes for AWS and covers routing, corrective retrieval, pause and resume, the ticket API and the evaluation metrics. The GitHub Actions workflow ([`ci.yml`](.github/workflows/ci.yml)) runs it, plus a secret scan, a Docker build, Terraform format and validation, and Helm lint.

Live AWS checks in `tests/test_guardrails.py` and `tests/test_feedback_loop.py` run only with `RUN_LIVE_AWS=1` and are not part of CI. Retrieval quality is measured separately with `python evaluation/run_eval.py` ([docs/EVALUATION.md](docs/EVALUATION.md)). More detail is in [docs/TESTING.md](docs/TESTING.md).

## Status and limitations

- The local application, Kubernetes deployment, and Prometheus/Grafana stack have been verified locally.
- The Bedrock, Comprehend, Knowledge Base and guardrail integrations, and the S3-backed human-review loop (escalate, answer, knowledge-base update, answered automatically next time), have been exercised against live AWS in `eu-west-1`. The A2I path (`REVIEW_BACKEND=a2i`) was exercised end to end against live AWS before A2I closed to new customers; it could not be re-run in the new account used for the S3-backed and EKS tests.
- The Terraform EKS stack was applied once to a real AWS account (eu-west-1, Kubernetes 1.35, two nodes) and destroyed the same day. The Helm chart ran there with an IRSA role; `/health`, `/ask`, the reviewer round trip and Prometheus scraping of `/metrics` all worked. The Bedrock guardrail occasionally returned its fallback for an answerable question (2 of 6 answerable asks that day), so this is a smoke test, not a load or accuracy measurement.
- The service is not production-hardened: `/ask` and `/tickets` have no authentication or rate limiting.
- How the confidence threshold (0.70) was chosen, including what went wrong first, is in [docs/CALIBRATION.md](docs/CALIBRATION.md).
- Measured results are in [docs/EVALUATION.md](docs/EVALUATION.md): on a 105-question hand-labelled set the right FAQ was the top hit for 94.1% of in-KB questions (98.5% in the top 3). At the calibrated threshold (0.70), 69% of answerable questions are answered automatically and 4.4% of all questions get a wrong answer. On 26 held-out questions the threshold never saw, the figures were 68% (95% CI 46–85%) and 3.8% (1–19%), so treat them as measured on a small set, not proven.
- Single replica only; scaling out needs a shared checkpoint store (not implemented).

## Repository layout

| Path | Contents |
| :--- | :--- |
| `app/` | FastAPI app, configuration, and the LangGraph workflow |
| `data/faqs/` | FAQ corpus used as the knowledge-base source |
| `lambda/` | A2I completion handler and feedback Lambda: turns a reviewed answer into a FAQ and re-ingests the knowledge base |
| `helm/` · `eks-example/` | Kubernetes packaging: Helm chart and example manifests |
| `terraform/` | AWS EKS and VPC infrastructure |
| `monitoring/` | Prometheus ServiceMonitor and Grafana dashboard |
| `scripts/` | Deployment helpers and load testing |
| `evaluation/` | Golden question set, metrics and the evaluation runner |
| `tests/` | Offline unit and workflow tests, plus opt-in live AWS tests |
| `video/` | Demo video pipeline |
| `docs/` | Local development, testing, and architecture notes |

> **Note on human review.** The demo above shows Amazon SageMaker A2I as the reviewer, and the A2I integration was built and tested end to end against live AWS. A2I has since moved to maintenance mode and no longer accepts new AWS customers, so a new account cannot create flow definitions. For that reason the service now defaults to an S3-backed review: the pending question is stored in the feedback bucket and a reviewer answers through `POST /tickets/{id}/answer`. The rest of the flow is unchanged. The original A2I path is still in the code behind `REVIEW_BACKEND=a2i` for accounts that already have A2I.

## Further reading

- [Agent workflow](docs/AGENT_WORKFLOW.md) · [Evaluation](docs/EVALUATION.md)
- [Local development](docs/LOCAL_DEVELOPMENT.md) · [Testing](docs/TESTING.md) · [Architecture diagram](docs/ARCHITECTURE_DIAGRAM.md)
- [AWS setup guide](AWS%20setup.md) · [Terraform](terraform/README.md) · [EKS example](eks-example/README.md)
- [How the demo video was built](video/README.md)
