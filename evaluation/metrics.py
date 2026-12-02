"""Pure metric functions for the evaluation harness.

Nothing here touches AWS, so everything is unit-tested offline
(tests/test_eval_metrics.py). evaluation/run_eval.py gathers the raw observations
from the real workflow and feeds them to these functions.

Vocabulary
----------
category   in_kb       an FAQ answers the question (``expected_source`` names it)
           not_in_kb   in scope for the platform but no FAQ covers it: the right
                       outcome is to escalate to a human
           off_topic   out of scope: the domain gate should refuse it
answered   the workflow chose to answer from the KB instead of escalating
correct    answered, and the retrieved FAQ is the expected one
wrong      answered but not from the expected FAQ, or answered a not_in_kb question
"""

import math
from typing import Dict, Iterable, List, Optional, Sequence


def basename(source: str) -> str:
    """'s3://bucket/faq_3.txt' -> 'faq_3.txt'."""
    return (source or "").rsplit("/", 1)[-1]


def rank_of(expected: str, ranked_sources: Sequence[str]) -> Optional[int]:
    """1-based position of the expected document in a ranked result list, or None."""
    for position, source in enumerate(ranked_sources, start=1):
        if basename(source) == expected:
            return position
    return None


def retrieval_metrics(ranks: Sequence[Optional[int]], ks: Iterable[int] = (1, 3, 5)) -> Dict[str, float]:
    """hit@k and MRR over the ranks of the expected document (None = not retrieved)."""
    n = len(ranks)
    result: Dict[str, float] = {"n": n}
    for k in ks:
        hits = sum(1 for rank in ranks if rank is not None and rank <= k)
        result[f"hit@{k}"] = hits / n if n else 0.0
    result["mrr"] = sum(1.0 / rank for rank in ranks if rank) / n if n else 0.0
    return result


def percentile(values: Sequence[float], p: float) -> float:
    """Nearest-rank percentile (p in 0..100). 0.0 for an empty list."""
    if not values:
        return 0.0
    ordered = sorted(values)
    index = max(0, math.ceil(p / 100.0 * len(ordered)) - 1)
    return ordered[index]


def latency_summary(latencies: Sequence[float]) -> Dict[str, float]:
    if not latencies:
        return {"mean": 0.0, "p50": 0.0, "p95": 0.0, "max": 0.0}
    return {
        "mean": sum(latencies) / len(latencies),
        "p50": percentile(latencies, 50),
        "p95": percentile(latencies, 95),
        "max": max(latencies),
    }


def threshold_sweep(items: Sequence[dict], thresholds: Sequence[float]) -> List[dict]:
    """How the answer/escalate decision behaves at each confidence threshold.

    Each item describes the *first* retrieval of one question::

        {"category": "in_kb" | "not_in_kb", "score": float, "correct": bool}

    ``correct`` is True when the top hit is the expected FAQ (always False for
    not_in_kb). Per threshold the row reports:

    * answered_rate         share of all questions answered automatically
    * coverage              share of in_kb questions answered correctly
    * wrong_answer_rate     share of all questions answered wrongly
    * precision             correct answers / answers given (None if no answers)
    * escalation_rate       1 - answered_rate
    * f1                    harmonic mean of precision and coverage
    """
    total = len(items)
    in_kb_total = sum(1 for item in items if item["category"] == "in_kb")
    rows = []
    for threshold in thresholds:
        answered = [item for item in items if item["score"] >= threshold]
        correct = [item for item in answered if item["category"] == "in_kb" and item["correct"]]
        wrong = len(answered) - len(correct)
        precision = len(correct) / len(answered) if answered else None
        coverage = len(correct) / in_kb_total if in_kb_total else 0.0
        if precision is None or (precision + coverage) == 0:
            f1 = 0.0
        else:
            f1 = 2 * precision * coverage / (precision + coverage)
        rows.append({
            "threshold": round(threshold, 4),
            "answered_rate": len(answered) / total if total else 0.0,
            "coverage": coverage,
            "wrong_answer_rate": wrong / total if total else 0.0,
            "precision": precision,
            "escalation_rate": 1 - (len(answered) / total if total else 0.0),
            "f1": f1,
        })
    return rows


def choose_threshold(rows: Sequence[dict], max_wrong_rate: float = 0.05) -> Optional[dict]:
    """Pick a threshold from sweep rows.

    Rule: among rows whose wrong_answer_rate is at most ``max_wrong_rate``, take the
    one with the highest coverage (ties go to the higher threshold, the safer one).
    If no row meets the cap, fall back to the row with the best F1.
    """
    if not rows:
        return None
    allowed = [row for row in rows if row["wrong_answer_rate"] <= max_wrong_rate]
    if allowed:
        return max(allowed, key=lambda row: (row["coverage"], row["threshold"]))
    return max(rows, key=lambda row: row["f1"])


def pipeline_metrics(results: Sequence[dict]) -> Dict[str, Optional[float]]:
    """Outcome metrics for the full routing policy (including the query-rewrite retry).

    Each result::

        {"category", "expected_source", "answered": bool, "source": str,
         "attempts": int, "first_attempt_answered": bool}
    """
    in_kb = [r for r in results if r["category"] == "in_kb"]
    not_in_kb = [r for r in results if r["category"] == "not_in_kb"]

    def is_correct(r: dict) -> bool:
        return bool(r["answered"]) and basename(r.get("source", "")) == r.get("expected_source")

    def share(part: int, whole: int) -> Optional[float]:
        return part / whole if whole else None

    correct = sum(1 for r in in_kb if is_correct(r))
    wrong = sum(1 for r in in_kb if r["answered"] and not is_correct(r)) \
        + sum(1 for r in not_in_kb if r["answered"])
    total = len(in_kb) + len(not_in_kb)

    first_missed = [r for r in in_kb if not r["first_attempt_answered"]]
    rescued = sum(1 for r in first_missed if is_correct(r))
    false_after_retry = sum(1 for r in not_in_kb if r["answered"] and not r["first_attempt_answered"])

    return {
        "questions": total,
        "in_kb_answered_correctly": share(correct, len(in_kb)),
        "in_kb_escalated": share(sum(1 for r in in_kb if not r["answered"]), len(in_kb)),
        "not_in_kb_escalated": share(sum(1 for r in not_in_kb if not r["answered"]), len(not_in_kb)),
        "wrong_answer_rate": share(wrong, total),
        "rewrite_rate": share(sum(1 for r in results if r["attempts"] > 1), total),
        "rewrite_rescue_rate": share(rescued, len(first_missed)),
        "false_answers_after_rewrite": false_after_retry,
    }


def gate_metrics(results: Sequence[dict]) -> Dict[str, Optional[float]]:
    """Domain-gate quality. Each result: {"category", "verdict": True | False | None}.

    verdict is True (in scope), False (refused) or None (the classifier errored).
    in_kb and not_in_kb questions should pass; off_topic questions should be refused.
    """
    in_scope = [r for r in results if r["category"] in ("in_kb", "not_in_kb")]
    off_topic = [r for r in results if r["category"] == "off_topic"]

    def share(part: int, whole: int) -> Optional[float]:
        return part / whole if whole else None

    decided = [r for r in results if r["verdict"] is not None]
    right = sum(
        1 for r in decided
        if (r["verdict"] is True) == (r["category"] != "off_topic")
    )
    return {
        "questions": len(results),
        "accuracy": share(right, len(decided)),
        "false_reject_rate": share(sum(1 for r in in_scope if r["verdict"] is False), len(in_scope)),
        "false_accept_rate": share(sum(1 for r in off_topic if r["verdict"] is True), len(off_topic)),
        "errors": sum(1 for r in results if r["verdict"] is None),
    }
