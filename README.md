# Multi-Agent Customer Support on AWS and Kubernetes

## See it in action

<p align="center">
  <img src="video/out/highlight-feedback-loop.gif" alt="Self-improving loop: a low-confidence question is escalated to SageMaker A2I, the human answer is written back to the knowledge base, and the same question is then answered automatically" width="900" />
</p>

<p align="center"><em>The self-improving loop: confidence 0.31 → escalated to a human via SageMaker A2I → answer written back to the knowledge base through EventBridge + Lambda → same question answered automatically (0.88).<br/>Simulated replay with mocked data. The real flows run in <code>app/api.py</code> and <code>app/main.py</code>.</em></p>

<!-- Replace the link below with the GitHub-hosted video URL (https://github.com/user-attachments/assets/...) once uploaded. -->
<p align="center"><strong>▶ <a href="video/out/multi-agent-demo.mp4">Watch the full 58-second demo</a></strong> · <a href="video/README.md">How the video was built</a></p>

A practical multi-agent customer support project built around FastAPI, LangGraph, Amazon Bedrock, Amazon Comprehend, and SageMaker A2I. The project demonstrates a real application flow for knowledge retrieval, sentiment analysis, confidence-based routing, guardrails, and human review escalation.

The repository is intentionally structured as both a working application and a realistic cloud-native learning project: it can run locally in Kubernetes, exposes Prometheus metrics, supports Grafana observability, and includes a Terraform-based EKS design for a dev/test AWS target.

## Table of contents

- [Executive summary](#executive-summary)
- [Architecture overview](#architecture-overview)
- [What is implemented and verified](#what-is-implemented-and-verified)
- [Key design decisions](#key-design-decisions)
- [Repository layout](#repository-layout)
- [Prerequisites](#prerequisites)
- [Local development quick start](#local-development-quick-start)
- [AWS configuration model](#aws-configuration-model)
- [Kubernetes and Helm](#kubernetes-and-helm)
- [Observability: Prometheus and Grafana](#observability-prometheus-and-grafana)
- [CI/CD quality gates](#cicd-quality-gates)
- [Terraform and AWS EKS target](#terraform-and-aws-eks-target)
- [Known limitations and honest boundaries](#known-limitations-and-honest-boundaries)
- [Security and secrets handling](#security-and-secrets-handling)
- [Troubleshooting and operational notes](#troubleshooting-and-operational-notes)
- [Final project status](#final-project-status)
- [Important links](#important-links)
- [Closing note](#closing-note)

---

## Executive summary

This project implements a multi-agent support workflow designed for the following flow:

1. A user submits a question via the API.
2. The app classifies whether the request is in-scope.
3. LangGraph orchestrates retrieval and analysis across knowledge-base, sentiment, and routing logic.
4. If the confidence is high and the answer is grounded, the app returns a final answer.
5. If the answer is low confidence, or the request is not safe or relevant, it routes to human review or a fallback path.

The codebase already contains a working local application stack, monitoring setup, environment abstractions, and AWS-aware configuration patterns. The AWS-backed application workflow has also been exercised against live AWS services. The Terraform EKS infrastructure target is a separate layer and has not yet been applied to AWS.

## Technology Stack

| Category | Technologies & Tools |
| :--- | :--- |
| **Orchestration & AI** | ![LangGraph](https://img.shields.io/badge/LangGraph-1C3C3C?style=flat&logo=langchain&logoColor=white) ![Amazon Bedrock](https://img.shields.io/badge/AWS%20Bedrock-FF9900?style=flat&logo=amazonaws&logoColor=white) ![Amazon Comprehend](https://img.shields.io/badge/Comprehend-FF9900?style=flat&logo=amazonaws&logoColor=white) ![SageMaker A2I](https://img.shields.io/badge/SageMaker-A2I-FF9900?style=flat&logo=amazonaws&logoColor=white) |
| **API & Backend** | ![FastAPI](https://img.shields.io/badge/FastAPI-005571?style=flat&logo=fastapi&logoColor=white) ![Python](https://img.shields.io/badge/Python-3776AB?style=flat&logo=python&logoColor=white) ![Uvicorn](https://img.shields.io/badge/Uvicorn-28A745?style=flat&logo=gunicorn&logoColor=white) |
| **Infrastructure & Packaging** | ![Docker](https://img.shields.io/badge/Docker-2496ED?style=flat&logo=docker&logoColor=white) ![Kubernetes](https://img.shields.io/badge/Kubernetes-326CE5?style=flat&logo=kubernetes&logoColor=white) ![Helm](https://img.shields.io/badge/Helm-0F1689?style=flat&logo=helm&logoColor=white) ![Terraform](https://img.shields.io/badge/Terraform-844FBA?style=flat&logo=terraform&logoColor=white) |
| **Observability** | ![Prometheus](https://img.shields.io/badge/Prometheus-E6522C?style=flat&logo=prometheus&logoColor=white) ![Grafana](https://img.shields.io/badge/Grafana-F46800?style=flat&logo=grafana&logoColor=white) |

---

## Architecture overview

The project follows this logical flow:

```text
Client / API Request
        ↓
FastAPI service (app/api.py)
        ↓
Domain classifier / request validation
        ↓
LangGraph orchestration
        ├── Knowledge Base retrieval via Bedrock
        ├── Sentiment analysis via Comprehend
        ├── Confidence routing / guardrail decision
        └── Human escalation via SageMaker A2I
        ↓
Final answer or escalated path
```

### Key design decisions

- **Domain restriction** is enforced in `app/api.py` via a lightweight boto3 `converse()` YES/NO classifier (not a Bedrock DENY topic, which blocks in-domain questions).
- **Bedrock Guardrail v4** — content filters are applied with HIGH severity and contextual grounding threshold checks.
- **LLM is skipped entirely** when the KB has no relevant answer, which prevents hallucinated responses.
- **Self-improving loop** — A2I human answers are written back to the KB and re-indexed automatically via EventBridge + Lambda.

### Architecture diagram

The architecture diagram should show the real runtime flow of the system: user request → FastAPI API → domain classifier → LangGraph orchestrator → knowledge retrieval, sentiment analysis, final answer generation, and human escalation. The implementation is centered around a FastAPI wrapper and a six-agent LangGraph workflow, with AWS Bedrock, Comprehend, A2I, Prometheus, and Grafana connected in the same flow.

For the exact diagram content, recommended tool, and export steps, see [docs/ARCHITECTURE_DIAGRAM.md](docs/ARCHITECTURE_DIAGRAM.md).

Final exported images:

![Architecture diagram](docs/architecture.png)

### Grafana dashboard overview

![Grafana dashboard overview](docs/grafana-dashboard-overview.png)

---

## What is implemented and verified

The repo is not a blank-slate project. It already contains a working multi-agent app and several verified operational layers.

### Verified locally

- FastAPI service runs and exposes health/readiness endpoints
- Prometheus metrics are emitted from the app
- Prometheus and Grafana run successfully in a local Kubernetes stack
- Helm chart lint and Kubernetes server-side manifest validation pass locally
- Terraform scaffold validates locally without needing a live AWS account
- CI workflow exists for app validation, Docker build checks, Terraform validation, and Helm lint
- Secret scan prevents basic credential leakage patterns in the repo

### AWS and cloud target status

The Bedrock, Comprehend, and SageMaker A2I application integrations have been tested against live AWS services. This verifies the app's runtime integrations, but does not verify the Terraform EKS infrastructure.

LocalStack testing exercised Terraform planning and VPC/network-related AWS API operations, but EKS cluster creation was blocked by the active LocalStack license. The Python smoke tests, Docker build, Terraform checks, Helm validation, and cleanup results are documented in the [testing plan](testing%20plan.md).

The dev/test EKS design has not yet been applied in a real AWS account. Creating it still requires an account with active billing, suitable IAM permissions, and approval for the VPC/EKS resources and associated costs.

The live AWS application testing is not an emulator test and is not part of the CI workflow described below.

---

## Key design decisions

- Domain restriction is enforced in the app layer to keep the workflow aligned with the supported business domain.
- Bedrock Guardrails and confidence checks prevent unsupported or low-confidence responses from being treated as reliable answers.
- The app avoids hallucinated answers when the KB has no strong result.
- A2I human review is used for escalations and feedback loop improvement.
- AWS configuration is centralized through a single `.env` model and shell loader scripts so environment values are reused consistently.
- Terraform uses a minimal EKS/VPC design with remote state and DynamoDB locking, but it is still a dev/test target rather than a production claim.

---

## Repository layout

The project is organized around the actual runtime flow of the system:

- `app/` — FastAPI wrapper, domain classifier, and AWS configuration layer
- `app/main.py` — LangGraph graph with six agent nodes for orchestration and escalation
- `data/faqs/` — source FAQ corpus used for retrieval grounding
- `helm/` — Kubernetes deployment manifests and Helm chart for the app
- `monitoring/` — Prometheus/Grafana configuration and dashboards
- `terraform/` — minimal EKS/VPC design for the AWS target environment
- `tests/` — smoke tests and validation checks for app behavior and guardrails

```text
.
├── app/                                 # FastAPI app, AWS config, and LangGraph orchestration
│   ├── api.py                          # HTTP entrypoint: domain gate, /ask endpoint, and Prometheus metrics
│   ├── config.py                      # Environment settings, AWS profile handling, and app config
│   └── main.py                        # Six-agent LangGraph workflow for retrieval, sentiment, routing, and escalation
├── data/                               # Project data and knowledge sources
│   └── faqs/                           # FAQ text corpus used for grounded retrieval answers
├── docs/                               # Project documentation and local setup references
│   ├── ARCHITECTURE_DIAGRAM.md         # Diagram generation guidance for the project runtime flow
│   ├── LOCAL_DEVELOPMENT.md            # Local developer workflow and run instructions
│   ├── TESTING.md                     # Testing commands and validation expectations
│   └── ...
├── eks-example/                        # Example Kubernetes manifests for an EKS-style deployment
│   ├── README.md
│   ├── namespace.yaml
│   ├── configmap.yaml
│   ├── secret.yaml
│   ├── deployment.yaml
│   └── service.yaml
├── helm/                               # Helm-based deployment packaging
│   └── multi-agent-langgraph/          # Application chart with templates and chart values
├── infra/                              # Infra artifacts and AWS-related references
│   ├── cloudformation-automation.yaml  # Example automation-focused CloudFormation setup
│   ├── cloudformation.yaml             # CloudFormation reference for deployment scaffolding
│   └── a2i_worker_template.xml         # A2I worker template definition
├── lambda/                             # Supporting Lambda logic
│   └── a2i_completion_handler.py      # Callback/processing logic for A2I completion flow
├── monitoring/                         # Observability deployment and dashboard assets
│   ├── app-servicemonitor.yaml         # Prometheus ServiceMonitor for the app
│   ├── multi-agent-langgraph-dashboard.json  # Grafana dashboard JSON for app metrics
│   └── grafana-dashboard-payload.json # Optional Grafana payload/config export
├── scripts/                            # Developer helpers and operational scripts
│   ├── check_for_secrets.py            # Basic secret scan guardrail
│   ├── load_aws_env.sh                # Bash loader for AWS environment values
│   ├── load_aws_env.ps1               # PowerShell loader for AWS environment values
│   ├── run_with_aws_env.sh            # Helper to run commands with AWS env loaded
│   ├── run_with_aws_env.ps1           # PowerShell equivalent helper
│   ├── realistic_load_test.py         # Realistic traffic generator for observability testing
│   └── ...
├── terraform/                          # Infrastructure-as-Code for the AWS target design
│   ├── README.md                      # Terraform usage and deployment notes
│   ├── main.tf                        # Core Terraform EKS/VPC resources
│   ├── providers.tf                   # Provider and backend configuration
│   ├── variables.tf                    # Input variables for the EKS design
│   ├── outputs.tf                     # Terraform outputs for resource access
│   └── ...
├── video/                              # Demo video pipeline: mocked demo page → Playwright → Remotion
│   ├── demo-page/                      # Deterministic console UI with mocked scenarios
│   ├── recorder/                       # Playwright frame-accurate recorder
│   ├── remotion/                       # Video composition (scenes, captions, audio)
│   └── out/                            # Rendered demo MP4 and README GIF
├── tests/                              # Validation suite for app quality gates
│   ├── test_app_health.py             # Health and readiness checks
│   ├── test_config.py                 # Config and environment validation
│   ├── test_feedback_loop.py          # Feedback-loop functionality checks
│   └── test_guardrails.py            # Guardrail and policy validation tests
├── .env                                # Local AWS and app environment values (developer local file)
├── .github/                            # GitHub automation and CI
│   └── workflows/
│       └── ci.yml                     # Build/test/validation workflow
├── AWS setup.md                       # AWS onboarding guide for personal cloud setup
├── Dockerfile                          # Container build definition for the app
├── requirements.txt                    # Python dependencies for the service
├── pratical-plan-to-excute.md          # Execution roadmap and project milestones
├── README.md                           # Main project landing page and overview
└── ...                                 # Additional project artifacts and examples
```

---

## Prerequisites

For local development and validation, the following are recommended:

- Python 3.11 or newer
- Docker
- Helm
- kubectl
- Terraform
- Git
- AWS CLI for future cloud configuration

For live AWS or EKS usage, you will also need:

- a real AWS account
- active billing
- IAM permissions for VPC, EKS, IAM, S3, and infrastructure resources
- a known AWS profile or access keys configured securely

---

## Local development quick start

### 1) Clone the repository

```bash
git clone <your-repo-url>
cd multi-agent-langgraph-aws
```

### 2) Install Python dependencies

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

On Windows PowerShell:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

### 3) Run the app locally

```bash
uvicorn app.api:api --host 0.0.0.0 --port 8080
```

Check health endpoints:

```bash
curl http://localhost:8080/health
curl http://localhost:8080/ready
curl http://localhost:8080/metrics
```

### 4) Run the smoke tests

```bash
python -m pytest tests/test_app_health.py tests/test_config.py -q
```

This is the same validation pattern used in CI.

---

## AWS configuration model

The project uses a single source of truth for AWS-related values via the `.env` file and helper scripts.

For the full explanation, see [AWS setup.md](AWS%20setup.md).

The general pattern is:

- one `.env` file for local developer configuration
- shell script loaders for Bash and PowerShell
- Docker / Helm / Terraform read the same values in a consistent way
- no hardcoded secret content is embedded in the codebase

Example pattern:

```bash
source ./scripts/load_aws_env.sh
load_aws_env .env
```

or:

```powershell
. .\scripts\load_aws_env.ps1 -EnvFile .env
```

---

## Kubernetes and Helm

The project includes a local Kubernetes deployment path for validation and learning. The Helm chart in `helm/multi-agent-langgraph` is used for the application deployment, including health checks and observability readiness.

Typical local flow:

```bash
helm lint helm/multi-agent-langgraph
helm install multi-agent-langgraph ./helm/multi-agent-langgraph --namespace default --create-namespace
kubectl get pods
kubectl get svc
```

The app includes readiness and liveness checks, and the service is designed to expose metrics and application endpoints in a Kubernetes environment.

---

## Observability: Prometheus and Grafana

The project includes a monitoring path based on Prometheus and Grafana. The app exposes Prometheus-formatted metrics via `/metrics`, and the monitoring stack scrapes those values for real-time dashboards.

### What is visible in Grafana

- request rate
- latency distribution
- error rate
- CPU and memory usage
- service health and operational metrics

The Grafana dashboard file is located in `monitoring/multi-agent-langgraph-dashboard.json`.

The local monitoring stack is part of the verified project state, and its output is intended to be reflected in the screenshots added to the repo and final presentation deck.

---

## CI/CD quality gates

The project includes a GitHub Actions workflow in `.github/workflows/ci.yml`.

The workflow validates:

- Python smoke tests
- secret scanning for suspicious credential patterns
- Docker build validation
- Terraform format/init/validate
- Helm lint

This gives the repo a validation baseline without claiming that the Terraform infrastructure is ready for or has been deployed to AWS.

---

## Terraform and AWS EKS target

The repo includes a Terraform scaffold under `terraform/` for a minimal dev/test AWS EKS target.

The intended architecture is:

- 1 VPC
- 3 public subnets
- 3 private subnets
- NAT gateway for private-subnet egress
- managed EKS control plane
- public endpoint enabled
- IRSA enabled
- managed node group with `t3.medium` workers
- 2 nodes initially, small autoscaling range for dev/test usage
- remote Terraform state in S3
- DynamoDB state locking

This is a designed architecture for a small AWS project target. The AWS-backed application flow has been tested live, but this infrastructure configuration has not been applied to a real AWS account.

---

## Known limitations and honest boundaries

The project is intentionally transparent about what is not yet live in AWS:

- the Terraform VPC/EKS design has not been applied to a real AWS account
- no real EKS workload deployment is claimed
- no real production deployment is claimed
- applying or tearing down the cloud infrastructure requires AWS permissions and billing approval

This honesty is part of the engineering quality of the repo.

---

## Security and secrets handling

The project follows these rules:

- no secrets are committed to the repository
- `.env` is local developer configuration for AWS values
- environment variables are loaded into the shell before commands run
- secret scanning checks are included in CI
- AWS credentials are never embedded into source files or images

---

## Troubleshooting and operational notes

Common debugging paths:

- app fails to start: check environment values and AWS profile setup
- Prometheus not scraping: validate the ServiceMonitor and service labels
- Grafana not reachable: verify the Grafana service and port-forward state
- Terraform validation fails: run `terraform fmt`, `terraform init -backend=false`, and `terraform validate`
- CI failure: read the failing job and rerun the exact command locally

---

## Final project status

This project has a verified local development/Kubernetes/observability path and the AWS-backed application workflow has been exercised against live Bedrock, Comprehend, and SageMaker A2I services. The Terraform VPC/EKS target is documented and statically validated in CI, but has not yet been applied to real AWS.

The project is therefore best described as:

- verified locally
- documented honestly
- application integrations tested against live AWS services
- infrastructure design ready for a separately approved AWS EKS validation

---

## Important links

- [AWS setup.md](AWS%20setup.md)
- [terraform/README.md](terraform/README.md)
- [eks-example/README.md](eks-example/README.md)
- [pratical-plan-to-excute.md](pratical-plan-to-excute.md)

---

## Closing note

The goal of this repository is not to claim more than it has proven. It is to show a real, working multi-agent application architecture, AWS-backed application integrations tested against live services, a clearly documented local Kubernetes and observability path, a realistic AWS/EKS design, and a disciplined engineering workflow for validating the infrastructure separately.
