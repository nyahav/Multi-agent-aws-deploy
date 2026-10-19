# Architecture diagram guide

This document explains exactly what the architecture diagram should show for this project and how to create it cleanly.

## Goal

The diagram should help a reviewer understand the real system in one glance:

- how a user request enters the application
- how the FastAPI layer validates the request
- how the LangGraph orchestrator routes work across multiple agents
- which AWS services are involved
- how monitoring and human review fit into the flow

The diagram is not meant to show a hypothetical future system. It should reflect the implementation that is actually in this repository.

---

## What the diagram should include

Use a single diagram with the following major blocks:

### 1) Client layer
- User / client
- HTTP request to the FastAPI app

### 2) Application layer
- FastAPI service in `app/api.py`
- domain classifier check
- request validation and off-topic filter

### 3) Multi-agent orchestration layer
- LangGraph graph in `app/main.py`
- Supervisor / routing step
- Knowledge Base agent
- Sentiment agent
- Join node
- Final answer generator with Bedrock guardrails
- Human review escalation path

### 4) AWS services
- Amazon Bedrock Agent Runtime for knowledge retrieval
- Amazon Bedrock LLM for final answer generation
- Amazon Comprehend for sentiment analysis
- SageMaker A2I for human escalation loop
- AWS environment configuration through local `.env` and loader scripts

### 5) Data and knowledge sources
- FAQ corpus in `data/faqs/`
- knowledge-base grounded response flow

### 6) Observability layer
- Prometheus scraping metrics from the FastAPI app
- Grafana dashboard for request rate, latency, errors, and resource usage

### 7) Deployment layer
- local Kubernetes / Helm deployment
- optional AWS EKS target design shown as a future cloud target, not as a claim of live deployment

---

## Recommended diagram style

The best option for a polished README is:

- Tool: diagrams.net (draw.io)
- Export format: PNG
- File name: `docs/architecture-diagram.png`
- Recommended size: 1600x900 or similar for GitHub readability

This is better than Mermaid in a GitHub README because it gives a more presentation-friendly architecture image and is easier to export for screenshots and demos.

---

## Recommended flow to draw

Use this flow in order:

1. Client
2. FastAPI API
3. Domain classifier
4. LangGraph orchestrator
5. KB agent -> Bedrock Agent Runtime
6. Sentiment agent -> Amazon Comprehend
7. Final generator -> Bedrock LLM + Guardrails
8. Human loop -> SageMaker A2I
9. Final answer back to client
10. Prometheus and Grafana next to the app as observability sidecar/monitoring flow

A good diagram should show the app as the center, with AWS services around it and monitoring on the side.

---

## Suggested diagram text

If you want the diagram to be easy to understand, label the main nodes like this:

- User Request
- FastAPI API
- Domain Classifier
- LangGraph Orchestrator
- Knowledge Agent
- Sentiment Agent
- Guardrail + Final Answer Generator
- SageMaker A2I Human Review
- FAQ Knowledge Base
- Prometheus
- Grafana
- AWS EKS / Kubernetes (optional deployment layer)

---

## Exact steps to create it

### Option A — recommended: diagrams.net

1. Open diagrams.net in your browser or desktop app.
2. Create a new blank diagram.
3. Add boxes for the components above.
4. Connect them with arrows to show the request flow.
5. Keep the layout left-to-right or top-to-bottom so it reads naturally.
6. Use a clean color scheme:
   - blue for app/API
   - green for AWS services
   - orange for monitoring
   - purple for human review
7. Export the final diagram as:
   - `docs/architecture-diagram.png`
8. Put the file in the repo and reference it from the README.

### Option B — GitHub Mermaid (simpler, lower quality)

You can also do this in Markdown with Mermaid, but it is less presentation-friendly for a portfolio README. Use it only if you want an inline diagram and do not need a polished screenshot.

---

## Example architecture description for the README

Use this as the concept text in the project summary:

> The architecture consists of a FastAPI entrypoint that validates the user request, routes it through a domain classifier, and passes it into a LangGraph orchestrator. The workflow uses a knowledge-retrieval agent backed by Amazon Bedrock Agent Runtime, a sentiment analysis agent using Amazon Comprehend, and a final answer generator using a guarded Bedrock LLM. When confidence is low or the response is not grounded, the workflow escalates to SageMaker A2I human review. The application metrics are collected through Prometheus and visualized in Grafana, while the deployment target is designed for Kubernetes and a minimal AWS EKS dev/test environment.

---

## Final recommendation

For this project, the best approach is:

- create the architecture diagram in diagrams.net
- export it as `docs/architecture-diagram.png`
- keep the README image reference simple and clean
- do not overclaim live AWS deployment in the diagram
- show the AWS/EKS pieces as the target architecture, not as an already-running production stack

This gives you a professional-looking README and keeps the project honest.
