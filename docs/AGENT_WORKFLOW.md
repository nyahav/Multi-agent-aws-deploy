# Agent workflow

How a question moves through the service, why it is built this way, and what it costs.
The code is in [`app/main.py`](../app/main.py) (graph and policy), [`app/api.py`](../app/api.py)
(HTTP, tickets and reviewer endpoints), [`app/human_review.py`](../app/human_review.py) (where reviews are stored and read) and
[`app/checkpointing.py`](../app/checkpointing.py) (state storage).

## Overview

```mermaid
flowchart TD
    A[POST /ask] --> G{Domain gate}
    G -- out of scope --> X[off_topic reply]
    G -- classifier error --> E503[503, fail closed]
    G -- in scope --> S[supervisor]
    S --> KB[kb: retrieve from Knowledge Base]
    S --> SE[sentiment: Comprehend]
    KB --> J[join_results]
    SE --> J
    J --> R{route_after_retrieval}
    R -- confident --> GEN[generator: LLM + Guardrail]
    R -- not confident, attempts left --> RW[rewrite: better search query]
    R -- not confident, no attempts left or negative sentiment --> ESC[escalate: open human review]
    RW -- new query --> KB
    RW -- no usable rewrite --> ESC
    GEN --> DONE([answered])
    ESC -- review started --> WAIT[await_human_review: graph pauses]
    ESC -- could not start --> FAIL([escalation_failed])
    WAIT -- reviewer answer --> HA([human_answered])
```

The nodes are specialised workflow steps. Only three of them call an LLM: the domain gate
(before the graph), `rewrite` and `generator`. The rest are deterministic code or AWS API
calls. The graph is not an autonomous agent: the routing policy is explicit and testable.

| Node | Responsibility |
| :--- | :--- |
| `supervisor` | Normalises the question and initialises the state (attempt counter, priority). Makes no decisions. |
| `kb` | Retrieves from the Bedrock Knowledge Base for `search_query` and keeps the **best** result across attempts. |
| `sentiment` | Amazon Comprehend sentiment of the original question. Runs in parallel with `kb`. |
| `join_results` | Barrier. Runs again after a retry, when `kb` finishes alone. |
| `rewrite` | Asks the LLM for a better search query. Used only for retrieval, never shown to the customer. |
| `generator` | Answers from the retrieved FAQ text only, under a Bedrock Guardrail. |
| `escalate` | Opens the human review: writes a pending record to the feedback bucket (`REVIEW_BACKEND=s3`, default) or starts a SageMaker A2I loop (`a2i`). Runs once per escalation. |
| `await_human_review` | Pauses the graph with `interrupt()` until the reviewer's answer is supplied. |

## Routing policy

`route_after_retrieval` decides what happens after each retrieval. `T` is
`KB_CONFIDENCE_THRESHOLD`, `M` is `NEGATIVE_SENTIMENT_MARGIN`, `N` is `KB_MAX_RETRIEVAL_ATTEMPTS`.

| Situation | Decision |
| :--- | :--- |
| score ≥ T (neutral, positive or mixed sentiment) | answer |
| sentiment is NEGATIVE and score ≥ T + M | answer |
| sentiment is NEGATIVE and score < T + M | escalate with high priority, **no retry** |
| score < T, attempts < N | rewrite the query and retry |
| score < T, attempts = N | escalate |

Why these rules:

* **One corrective retry.** A short, informal or emotional question often scores low even when
  the FAQ answers it ("wen does the market open"). Rewriting it into a clean search query
  frequently recovers the match for the price of one cheap LLM call and one retrieval. More
  than one retry adds latency and cost with diminishing returns, so `N` defaults to 2 total
  attempts. The `evaluation/` harness reports how many questions the retry rescues and
  whether it ever causes a wrong answer.
* **Keep the best result.** A rewrite can score worse than the original. The `kb` node only
  replaces the stored result when the new score is higher, so a bad rewrite cannot make things
  worse.
* **Negative sentiment raises the bar.** A wrong answer costs more when the customer is already
  upset, so they must clear a higher confidence bar, and they do not wait for a retry. The
  review task carries `priority: high`. Set `NEGATIVE_SENTIMENT_MARGIN=0` to turn this off.
* **A failed rewrite escalates.** If the rewrite call fails or returns the same query there is
  nothing new to retrieve, so the question goes to a human instead of looping.

## Human review: pause and resume

An escalated question does not finish. The graph pauses, its state is checkpointed, and the
client gets a ticket.

```mermaid
sequenceDiagram
    participant C as Client
    participant API as /ask and /tickets
    participant G as LangGraph + checkpointer
    participant R as Reviewer
    participant S as Feedback bucket (S3)
    participant L as Lambda
    participant KB as Knowledge Base

    C->>API: POST /ask
    API->>G: invoke(question, thread_id = ticket id)
    G->>S: write reviews/pending/ticket-<id>.json
    G-->>G: interrupt() and checkpoint
    API-->>C: status pending_human_review, ticket_id
    R->>API: POST /tickets/id/answer (X-Reviewer-Token)
    API->>S: write reviews/answers/ticket-<id>.json
    API->>L: invoke (completion event)
    L->>KB: write FAQ to S3 and start ingestion
    C->>API: GET /tickets/id
    API->>S: read the answer
    API->>G: invoke(Command(resume=answer))
    API-->>C: status answered, answer
```

### Two nodes, on purpose

LangGraph resumes an interrupted graph by **re-running the interrupted node from its first
line**. If opening the review lived in the same node as `interrupt()`, every resume would
open a second review task. So `escalate` performs the side effect once and is checkpointed, and
`await_human_review` contains nothing but the `interrupt()`. `tests/test_workflow.py` asserts
that a resume opens exactly one review.

### Resuming: polling, not callbacks

The first `GET /tickets/{id}` after the reviewer submits finds the result, resumes the graph and
returns the answer. Later calls return the same answer from the checkpoint.

* **Why polling.** The alternative is for the Lambda to call back into the service. That needs
  an inbound path from Lambda to the pods, a shared secret and retry handling. Polling needs
  no new network path or secret, at the cost of the client having to poll.
* **Where the answer is stored for the KB.** Independently of the ticket, the Lambda still
  writes the human answer to S3 and starts a Knowledge Base ingestion, so the question is
  answered automatically next time. The two paths do not depend on each other.
* **Concurrency.** Resuming is guarded by a lock and re-checks that the graph is still paused,
  so two clients polling at once resume it once.

### API contract

`POST /ask` request: `{"question": "..."}` (1 to 1000 characters).

| `status` | Meaning | `ticket_id` |
| :--- | :--- | :--- |
| `answered` | Answered from the knowledge base. `source` names the FAQ document. | none |
| `pending_human_review` | Escalated. `answer` is an interim message. Poll `/tickets/{ticket_id}`. | present |
| `escalation_failed` | The review could not be started. Contact support directly. | none |
| `off_topic` | Refused by the domain gate. | none |

`GET /tickets/{ticket_id}` returns `pending_human_review`, `answered` (with the reviewer's
answer) or `failed`. It returns 404 for an unknown or malformed id and 503 when the review
status could not be read (safe to retry).

## State and checkpointing

LangGraph persists the graph state at every step in a *checkpointer*. Interrupts require one.

| `CHECKPOINT_BACKEND` | Behaviour |
| :--- | :--- |
| `memory` (default) | Fast, no dependencies. State is lost on restart, so open tickets return 404 afterwards. |
| `sqlite` | A file at `CHECKPOINT_PATH`. Survives restarts of one instance. On Kubernetes enable `persistence.enabled`. |

Requests that finish without a human are deleted from the checkpoint store immediately, so it
holds only open and answered tickets.

**Limits, stated plainly:**

* State is not shared between replicas. A ticket can only be resumed by the instance that holds
  it, so the Helm chart refuses `replicaCount > 1`. Scaling out needs a shared store such as
  Postgres (`langgraph-checkpoint-postgres`); that backend is not implemented here.
* Answered tickets are kept so that repeated polls return the answer. There is no expiry job.
  The store grows with the number of escalations, which is small, but it is unbounded.

## Failure modes

| What fails | What happens |
| :--- | :--- |
| Domain classifier errors or returns an unexpected verdict | `503`. The question is never let through unchecked. |
| Knowledge Base call fails | Treated as score 0, so the query is rewritten once and then escalated. |
| Rewrite LLM call fails, or returns the same query | Escalated without a second retrieval. |
| Guardrail not configured | The generator refuses to call the model and returns the fallback. |
| Guardrail intervenes | The fallback message is returned, never Bedrock's blocked-output text. |
| Opening the review fails (S3 write, or A2I `start_human_loop`) | `escalation_failed`. The graph does not pause, so nothing waits forever. |
| Reviewer's loop failed or was stopped (A2I) | `GET /tickets/{id}` returns `failed`. |
| Reviewer answers but the feedback Lambda cannot be invoked | The answer is stored and the ticket resumes; the response has `kb_update_triggered: false` and the knowledge base is not updated. |
| `REVIEWER_TOKEN` not set | The reviewer endpoints return 503. A wrong token returns 401. |
| Reading the review result (S3 or A2I) fails | `GET /tickets/{id}` returns 503 and the graph stays paused for the next poll. |
| Service restarts with the `memory` backend | Open tickets are lost (404). Use `sqlite` with persistence. |

## IAM permissions

The service role needs, in addition to the existing Bedrock and Comprehend access:

* `s3:GetObject`, `s3:PutObject` and `s3:ListBucket` on the feedback bucket (pending reviews and answers)
* `lambda:InvokeFunction` on the feedback Lambda (`REVIEW_BACKEND=s3`)
* `sagemaker:StartHumanLoop` and `sagemaker:DescribeHumanLoop` (`REVIEW_BACKEND=a2i` only)
* `bedrock:Retrieve` (Knowledge Base), `bedrock:InvokeModel` (and `bedrock:ApplyGuardrail` when a
  guardrail is attached), `comprehend:DetectSentiment`

Check these against your account's policies before relying on the list.

## Configuration

| Variable | Default | Effect |
| :--- | :--- | :--- |
| `KB_CONFIDENCE_THRESHOLD` | `0.70` | Minimum retrieval score to answer automatically. Chosen on a tuning split and checked on held-out questions; the reasoning is in [CALIBRATION.md](CALIBRATION.md). |
| `KB_MAX_RETRIEVAL_ATTEMPTS` | `2` | Total retrieval attempts. `1` disables the rewrite and retry. |
| `NEGATIVE_SENTIMENT_MARGIN` | `0.05` | Extra score required for NEGATIVE sentiment. `0` disables. |
| `CHECKPOINT_BACKEND` | `memory` | `memory` or `sqlite`. |
| `CHECKPOINT_PATH` | `checkpoints.sqlite` | SQLite file when the backend is `sqlite`. |

## Observability

Prometheus metrics added for the workflow (the HTTP metrics already existed):

| Metric | Labels | Use |
| :--- | :--- | :--- |
| `agent_outcomes_total` | `status` | Share of answered vs escalated vs off-topic requests. |
| `query_rewrites_total` | `result` = improved, no_gain, unchanged, failed | Whether corrective retrieval is worth its cost. |
| `human_escalations_total` | `priority`, `result` = started, failed | Reviewer workload and escalation failures. |
| `tickets_resumed_total` | none | Reviews that reached a customer. |

Useful queries: escalation share
`sum(rate(agent_outcomes_total{status="pending_human_review"}[15m])) / sum(rate(agent_outcomes_total{status!="off_topic"}[15m]))`,
rewrite effectiveness `sum(rate(query_rewrites_total{result="improved"}[1h])) / sum(rate(query_rewrites_total[1h]))`.
The Grafana dashboard in [`monitoring/`](../monitoring/multi-agent-langgraph-dashboard.json) has panels for these.
HTTP metrics are labelled by route template (`/tickets/{ticket_id}`), not the raw URL, so
ticket ids cannot create unbounded label values.

## Not done

* Autonomous tool-using agents. The workflow is a fixed graph by design.
* A shared checkpoint store for multi-replica deployments.
* Ticket expiry and a push notification to the customer when a review completes.
* Authentication and rate limiting on `/ask` and `/tickets`.
* Evaluating generated answers (faithfulness). See [EVALUATION.md](EVALUATION.md).
