"""Threshold calibration with a held-out set. Pure logic: nothing here touches AWS.

evaluation/calibrate.py records, once per question, what the real workflow observes
(first retrieval, sentiment, the rewritten query's retrieval). This module then
*replays* the production routing policy over those observations for any threshold,
so many thresholds can be compared without calling AWS again.

Why a held-out set: choosing the threshold on the same questions it is then measured
on makes the result look better than it is. The questions are split once; the
threshold is chosen on the tuning part only and every number reported for the
held-out part comes from a threshold that never saw those questions.

The split keeps all questions about the same FAQ on the same side, so a paraphrase
in the held-out part cannot have a near-duplicate in the tuning part.
"""

import hashlib
import math
from typing import Callable, Dict, List, Optional, Sequence, Tuple

from evaluation.metrics import basename

TUNE_FRACTION = 0.7


# --------------------------------------------------------------------------
# Split
# --------------------------------------------------------------------------

def _stable_key(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def split_golden(items: Sequence[dict], tune_fraction: float = TUNE_FRACTION) -> Tuple[List[dict], List[dict]]:
    """Deterministic split into (tune, held_out) that never separates questions of one FAQ.

    In-KB questions are grouped by ``expected_source``; groups are ordered by a stable hash
    and assigned to the tuning side until it holds ``tune_fraction`` of the in-KB questions.
    not_in_kb questions have no FAQ, so they are split individually, by the same rule.
    Off-topic questions are ignored (they only test the domain gate).
    """
    tune: List[dict] = []
    held_out: List[dict] = []

    in_kb_groups: Dict[str, List[dict]] = {}
    for item in items:
        if item["category"] == "in_kb":
            in_kb_groups.setdefault(item["expected_source"], []).append(item)
    groups = sorted(in_kb_groups.values(), key=lambda g: _stable_key(g[0]["expected_source"]))
    target = tune_fraction * sum(len(g) for g in groups)
    placed = 0
    for group in groups:
        if placed < target:
            tune.extend(group)
            placed += len(group)
        else:
            held_out.extend(group)

    singles = sorted((i for i in items if i["category"] == "not_in_kb"), key=lambda i: _stable_key(i["id"]))
    cut = round(tune_fraction * len(singles))
    tune.extend(singles[:cut])
    held_out.extend(singles[cut:])

    key = lambda i: i["id"]  # noqa: E731
    return sorted(tune, key=key), sorted(held_out, key=key)


# --------------------------------------------------------------------------
# Replay of the routing policy
# --------------------------------------------------------------------------

def replay_outcome(record: dict, route: Callable[[dict], str], use_rewrite: bool = True) -> dict:
    """What the workflow would do for one recorded question under the current ``route``.

    ``record`` holds: first_score, first_source, sentiment, rewrite_ok, second_score,
    second_source. The best result across attempts is kept, exactly like the workflow.
    """
    state = {
        "confidence": record["first_score"],
        "retrieval_attempts": 1,
        "sentiment": record["sentiment"],
    }
    source = record["first_source"]
    decision = route(state)
    attempts = 1
    if decision == "rewrite":
        if use_rewrite and record["rewrite_ok"]:
            attempts = 2
            if record["second_score"] > record["first_score"]:
                state["confidence"] = record["second_score"]
                source = record["second_source"]
            state["retrieval_attempts"] = 2
            decision = route(state)
            if decision == "rewrite":  # only one rewrite is recorded
                decision = "human"
        else:
            decision = "human"
    return {"answered": decision == "generator", "source": source, "attempts": attempts}


# --------------------------------------------------------------------------
# Scoring
# --------------------------------------------------------------------------

def wilson(successes: int, n: int, z: float = 1.96) -> Tuple[float, float]:
    """95% Wilson score interval for a proportion. (0, 0) when n is 0."""
    if n == 0:
        return 0.0, 0.0
    p = successes / n
    denom = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denom
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom
    return max(0.0, centre - half), min(1.0, centre + half)


def score(records: Sequence[dict], route: Callable[[dict], str], use_rewrite: bool = True) -> dict:
    """Outcome rates of the policy over in_kb and not_in_kb records.

    ``wrong`` = answered, but not from the expected FAQ (in_kb) or a question no FAQ covers.
    """
    in_kb = not_in_kb = correct = wrong_in_kb = leaked = rewrites = 0
    for record in records:
        outcome = replay_outcome(record, route, use_rewrite)
        rewrites += outcome["attempts"] > 1
        if record["category"] == "in_kb":
            in_kb += 1
            if outcome["answered"]:
                if basename(outcome["source"]) == record["expected_source"]:
                    correct += 1
                else:
                    wrong_in_kb += 1
        else:
            not_in_kb += 1
            leaked += outcome["answered"]
    n = in_kb + not_in_kb
    wrong = wrong_in_kb + leaked
    return {
        "n": n,
        "in_kb": in_kb,
        "not_in_kb": not_in_kb,
        "correct_answers": correct,
        "wrong_answers": wrong,
        "wrong_in_kb": wrong_in_kb,
        "not_in_kb_answered": leaked,
        "in_kb_answered_correctly": correct / in_kb if in_kb else 0.0,
        "in_kb_escalated": (in_kb - correct - wrong_in_kb) / in_kb if in_kb else 0.0,
        "wrong_rate": wrong / n if n else 0.0,
        "wrong_rate_ci": wilson(wrong, n),
        "answered_correctly_ci": wilson(correct, in_kb),
        "not_in_kb_leak_rate": leaked / not_in_kb if not_in_kb else 0.0,
        "rewrite_share": rewrites / n if n else 0.0,
    }


def sweep(records: Sequence[dict], thresholds: Sequence[float], make_route: Callable[[float], Callable[[dict], str]],
          use_rewrite: bool = True) -> List[dict]:
    rows = []
    for threshold in thresholds:
        row = score(records, make_route(threshold), use_rewrite)
        row["threshold"] = threshold
        rows.append(row)
    return rows


def choose_threshold(rows: Sequence[dict], max_wrong_rate: float) -> Optional[float]:
    """Highest share of in-KB questions answered correctly with at most ``max_wrong_rate`` wrong
    answers; ties go to the higher (safer) threshold. None when no threshold qualifies."""
    allowed = [r for r in rows if r["wrong_rate"] <= max_wrong_rate]
    if not allowed:
        return None
    best = max(allowed, key=lambda r: (r["in_kb_answered_correctly"], r["threshold"]))
    return best["threshold"]


# --------------------------------------------------------------------------
# Report
# --------------------------------------------------------------------------

def _pct(x: float) -> str:
    return f"{x * 100:.1f}%"


def _ci(interval: Tuple[float, float]) -> str:
    return f"{interval[0] * 100:.0f}–{interval[1] * 100:.0f}%"


def render_markdown(result: dict) -> str:
    tune, held = result["tune_size"], result["held_out_size"]
    chosen = result["chosen_threshold"]
    lines = [
        f"_Generated {result['generated_at']}. Questions were split once: {tune['n']} for tuning "
        f"({tune['in_kb']} in_kb, {tune['not_in_kb']} not_in_kb) and {held['n']} held out "
        f"({held['in_kb']} in_kb, {held['not_in_kb']} not_in_kb). All questions about one FAQ stay on the same side._",
        "",
        f"Rule: on the tuning set, the threshold with the most in-KB questions answered correctly while at most "
        f"{_pct(result['max_wrong_rate'])} of all questions get a wrong answer.",
        "",
        "### Tuning set: threshold sweep (with the query rewrite)",
        "",
        "| Threshold | In-KB answered correctly | In-KB escalated | Wrong answers | Not-in-KB answered |",
        "| ---: | ---: | ---: | ---: | ---: |",
    ]
    for row in result["sweep"]:
        mark = " **<**" if row["threshold"] == chosen else ""
        lines.append(
            f"| {row['threshold']:.2f}{mark} | {_pct(row['in_kb_answered_correctly'])} | {_pct(row['in_kb_escalated'])} "
            f"| {_pct(row['wrong_rate'])} | {_pct(row['not_in_kb_leak_rate'])} |"
        )
    lines += [
        "",
        f"Chosen threshold: **{chosen if chosen is not None else 'none qualifies'}**.",
        "",
        "### Held-out set: the numbers to quote",
        "",
        "The held-out questions had no part in choosing the threshold. Intervals are 95% Wilson intervals "
        "and are wide: with this few questions a difference of a few points is noise.",
        "",
        "| Setting | In-KB answered correctly | In-KB escalated | Wrong answers (all questions) | Not-in-KB answered | Used a rewrite |",
        "| :--- | ---: | ---: | ---: | ---: | ---: |",
    ]
    for label, s in result["held_out_rows"]:
        lines.append(
            f"| {label} | {_pct(s['in_kb_answered_correctly'])} ({_ci(s['answered_correctly_ci'])}) "
            f"| {_pct(s['in_kb_escalated'])} | {_pct(s['wrong_rate'])} ({_ci(s['wrong_rate_ci'])}) "
            f"| {_pct(s['not_in_kb_leak_rate'])} | {_pct(s['rewrite_share'])} |"
        )
    return "\n".join(lines) + "\n"
