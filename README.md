# Multi-Agent Customer Support on AWS and Kubernetes

<p align="center">
  <img src="video/out/highlight-feedback-loop.gif" alt="Self-improving loop: a low-confidence question is escalated to SageMaker A2I, the human answer is written back to the knowledge base, and the same question is then answered automatically" width="900" />
</p>

<p align="center"><strong><a href="https://github.com/user-attachments/assets/7704c157-7519-4056-8d67-584bd62e0a2a">▶ Full 58-second demo</a></strong> · <a href="video/README.md">How the video was built</a></p>

A customer-support service built with **FastAPI**, **LangGraph**, and **AWS managed AI services**. Each question is checked for domain relevance, grounded in a Bedrock knowledge base, scored for confidence, and either answered by an LLM under guardrails or escalated to a human reviewer through **SageMaker A2I**. Human answers are written back to the knowledge base, so the same question is answered automatically the next time.

The project also covers the operational side: a Helm chart for Kubernetes, Prometheus metrics with a Grafana dashboard, a Terraform design for an EKS environment, and CI quality gates.

## Architecture

```text
POST /ask
   │
   ▼
Domain gate (Bedrock Converse, YES/NO)
   │
   ▼
LangGraph workflow
   ├── KB agent        Bedrock Knowledge Base retrieval
   ├── Sentiment agent Amazon Comprehend
   └── Router          confidence ≥ threshold ?
          ├── yes → Generator (Bedrock LLM + Guardrails, answers only from the retrieved FAQ)
          └── no  → Human agent (SageMaker A2I review)
                       └── Lambda → S3 → KB re-ingestion (self-improving loop)
```

![Architecture diagram](docs/architecture.png)

## Key features

- **Domain gate** rejects off-topic questions before any retrieval runs.
- **Confidence-based routing** answers from the knowledge base only when retrieval is strong enough, and escalates otherwise.
- **Grounded generation.** The LLM is constrained to the retrieved FAQ text, and Bedrock Guardrails apply content filters and contextual grounding checks.
- **Human-in-the-loop feedback.** A2I review results are written to S3 and re-ingested into the knowledge base by a Lambda function.
- **Production-style operations.** Health and readiness endpoints, Prometheus metrics, a Helm chart, and Kubernetes manifests.

## Quick start (local)

Requires Python 3.11+ and AWS credentials for a profile that can access the Bedrock, Comprehend, and A2I resources.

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
| `FEEDBACK_BUCKET`, `FLOW_ARN` | A2I human-review output bucket and flow definition |
| `GUARDRAIL_ID`, `GUARDRAIL_VERSION` | Bedrock Guardrail applied to generated answers |
| `LLM_MODEL_ID` | Bedrock model used for answer generation |
| `KB_NUM_RESULTS`, `KB_CONFIDENCE_THRESHOLD` | Retrieval depth and the routing threshold |

## Deployment

**Kubernetes (Helm).** The chart in [`helm/multi-agent-langgraph`](helm/multi-agent-langgraph) includes liveness and readiness probes.

```bash
helm lint helm/multi-agent-langgraph
helm install multi-agent-langgraph ./helm/multi-agent-langgraph --namespace default --create-namespace
```

**AWS EKS (Terraform).** [`terraform/`](terraform/README.md) contains a minimal dev/test environment: a VPC with public and private subnets, a managed EKS cluster with IRSA, a managed node group, and remote state in S3 with DynamoDB locking.

## Observability

- `/metrics` exposes Prometheus metrics (request count and latency by method, path, and status).
- [`monitoring/app-servicemonitor.yaml`](monitoring/app-servicemonitor.yaml) configures scraping.
- [`monitoring/multi-agent-langgraph-dashboard.json`](monitoring/multi-agent-langgraph-dashboard.json) provides a Grafana dashboard for request rate, latency, error rate, and resource usage.

## Testing and CI

```bash
python -m pytest tests/test_app_health.py tests/test_config.py -q
```

The GitHub Actions workflow ([`ci.yml`](.github/workflows/ci.yml)) runs the smoke tests, a secret scan, a Docker build, Terraform format and validation, and Helm lint.

`tests/test_guardrails.py` and `tests/test_feedback_loop.py` exercise live AWS resources. They require the environment variables above and are run manually, not in CI. More detail is in [docs/TESTING.md](docs/TESTING.md).

## Status and limitations

- The local application, Kubernetes deployment, and Prometheus/Grafana stack have been verified locally.
- The Bedrock, Comprehend, and A2I integrations have been exercised against live AWS services.
- The Terraform EKS design is validated statically in CI but has not been applied to an AWS account.
- The service is not production-hardened: `/ask` has no authentication or rate limiting.

## Repository layout

| Path | Contents |
| :--- | :--- |
| `app/` | FastAPI app, configuration, and the LangGraph workflow |
| `data/faqs/` | FAQ corpus used as the knowledge-base source |
| `lambda/` | A2I completion handler (feedback loop) |
| `helm/` · `eks-example/` | Kubernetes packaging: Helm chart and example manifests |
| `terraform/` | AWS EKS and VPC infrastructure |
| `monitoring/` | Prometheus ServiceMonitor and Grafana dashboard |
| `scripts/` | Deployment helpers and load testing |
| `tests/` | Smoke tests and live AWS integration tests |
| `video/` | Demo video pipeline |
| `docs/` | Local development, testing, and architecture notes |

## Further reading

- [Local development](docs/LOCAL_DEVELOPMENT.md) · [Testing](docs/TESTING.md) · [Architecture diagram](docs/ARCHITECTURE_DIAGRAM.md)
- [AWS setup guide](AWS%20setup.md) · [Terraform](terraform/README.md) · [EKS example](eks-example/README.md)
- [How the demo video was built](video/README.md)
