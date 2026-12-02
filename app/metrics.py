"""Prometheus metrics for the AI workflow.

The HTTP-level metrics (request count and latency) live in app/api.py. These
counters describe what the workflow *decided*, which is what you need to judge
answer quality and cost in production: how often it answers, retries, or
escalates, and how often a query rewrite actually helps.
"""

from prometheus_client import Counter

AGENT_OUTCOMES = Counter(
    "agent_outcomes_total",
    "Final status of /ask requests that reached the workflow",
    labelnames=("status",),
)

QUERY_REWRITES = Counter(
    "query_rewrites_total",
    "Corrective-retrieval rewrites by result "
    "(improved: better KB score; no_gain: not better; unchanged: rewrite equal to the query; failed: LLM error)",
    labelnames=("result",),
)

HUMAN_ESCALATIONS = Counter(
    "human_escalations_total",
    "Attempts to start a human review (A2I) loop",
    labelnames=("priority", "result"),
)

TICKETS_RESUMED = Counter(
    "tickets_resumed_total",
    "Escalated tickets resumed with a reviewer's answer",
)
