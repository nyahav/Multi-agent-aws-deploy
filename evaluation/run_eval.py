"""Evaluate the support workflow against the golden question set.

This calls real AWS services (Bedrock Knowledge Base, Bedrock Converse for the domain
gate and query rewrite, Comprehend), so it needs the environment from .env.example
and costs a small amount per run. It never starts a human review and never calls the
answer generator, so it has no side effects.

What is measured (details and caveats in docs/EVALUATION.md):

* retrieval quality: hit@k and MRR of the expected FAQ for the original query
* routing policy: answered correctly / wrongly / escalated, and what the query-rewrite
  retry rescues, using the production node functions (not a copy of their logic)
* domain gate: false rejects and false accepts
* a confidence-threshold sweep with a suggested threshold

Usage::

    python evaluation/run_eval.py                    # full run, prints a report
    python evaluation/run_eval.py --limit 20         # quick smoke run
    python evaluation/run_eval.py --update-docs      # also refresh docs/EVALUATION.md
"""

import argparse
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from evaluation import metrics, report as report_module  # noqa: E402
from evaluation.golden import load_golden_set  # noqa: E402

DEFAULT_GOLDEN = ROOT / "evaluation" / "golden_set.jsonl"
DEFAULT_OUTPUT = ROOT / "evaluation" / "results"
DOCS_FILE = ROOT / "docs" / "EVALUATION.md"
THRESHOLDS = [round(0.50 + 0.05 * step, 2) for step in range(10)]  # 0.50 .. 0.95
MAX_MISSES_LISTED = 15


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--golden", type=Path, default=DEFAULT_GOLDEN, help="golden set (JSON lines)")
    parser.add_argument("--limit", type=int, default=0, help="evaluate only the first N questions")
    parser.add_argument("--max-wrong-rate", type=float, default=0.05,
                        help="cap on wrong answers when suggesting a threshold (default 0.05)")
    parser.add_argument("--no-sentiment", action="store_true",
                        help="skip Comprehend and treat every question as NEUTRAL")
    parser.add_argument("--skip-gate", action="store_true", help="skip the domain-gate evaluation")
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT, help="where the JSON report is written")
    parser.add_argument("--update-docs", action="store_true", help="write the results into docs/EVALUATION.md")
    return parser.parse_args(argv)


def evaluate_pipeline(question: str, main, use_sentiment: bool) -> dict:
    """Run the production routing nodes for one question, without the generator or A2I."""
    state = {
        "question": question,
        "search_query": question,
        "retrieval_attempts": 0,
        "rewrite_ok": False,
        "sentiment": "NEUTRAL",
    }
    state.update(main.knowledge_agent(state))
    if use_sentiment:
        state.update(main.sentiment_agent(state))

    decision = main.route_after_retrieval(state)
    first_attempt_answered = decision == "generator"
    while decision == "rewrite":
        state.update(main.rewrite_query(state))
        if not state.get("rewrite_ok"):
            decision = "human"
            break
        state.update(main.knowledge_agent(state))
        decision = main.route_after_retrieval(state)

    return {
        "answered": decision == "generator",
        "first_attempt_answered": first_attempt_answered,
        "source": state.get("kb_source", ""),
        "attempts": state.get("retrieval_attempts", 1),
        "confidence": state.get("confidence", 0.0),
    }


def run(args) -> dict:
    items = load_golden_set(args.golden)
    if args.limit:
        items = items[: args.limit]

    # Imported here so that --help works without AWS configuration.
    from app import api, main

    errors = 0
    gate_results, pipeline_results, sweep_items, latencies, ranks, misses = [], [], [], [], [], []

    for position, item in enumerate(items, start=1):
        category, question = item["category"], item["question"]
        print(f"[{position}/{len(items)}] {item['id']} {category}: {question[:60]}", flush=True)

        if not args.skip_gate:
            try:
                verdict = api._is_in_domain(question)
            except api.DomainCheckError:
                verdict = None
            gate_results.append({"category": category, "verdict": verdict})

        if category == "off_topic":
            continue  # nothing to retrieve: the gate is what is being tested

        try:
            hits = main.retrieve(question)
            started = time.perf_counter()
            outcome = evaluate_pipeline(question, main, use_sentiment=not args.no_sentiment)
            latencies.append(time.perf_counter() - started)
        except Exception as exc:  # AWS error: record and move on
            errors += 1
            print(f"    skipped: {exc}", flush=True)
            continue

        expected = item.get("expected_source")
        top_correct = bool(hits) and metrics.basename(hits[0]["source"]) == expected
        sweep_items.append({
            "category": category,
            "score": hits[0]["score"] if hits else 0.0,
            "correct": top_correct if category == "in_kb" else False,
        })
        pipeline_results.append({
            "category": category,
            "expected_source": expected,
            "answered": outcome["answered"],
            "source": outcome["source"],
            "attempts": outcome["attempts"],
            "first_attempt_answered": outcome["first_attempt_answered"],
        })

        if category == "in_kb":
            rank = metrics.rank_of(expected, [hit["source"] for hit in hits])
            ranks.append(rank)
            if rank != 1:
                misses.append({
                    "id": item["id"],
                    "question": question,
                    "expected": expected,
                    "rank": rank,
                    "top": metrics.basename(hits[0]["source"]) if hits else "no results",
                })

    sweep = metrics.threshold_sweep(sweep_items, THRESHOLDS)
    count = lambda name: sum(1 for item in items if item["category"] == name)  # noqa: E731
    return {
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
        "config": {
            "threshold": main.KB_CONFIDENCE_THRESHOLD,
            "max_attempts": main.KB_MAX_RETRIEVAL_ATTEMPTS,
            "negative_margin": main.NEGATIVE_SENTIMENT_MARGIN,
            "num_results": main.KB_NUM_RESULTS,
            "sentiment": not args.no_sentiment,
            "questions": len(items),
            "in_kb": count("in_kb"),
            "not_in_kb": count("not_in_kb"),
            "off_topic": count("off_topic"),
        },
        "errors": errors,
        "gate": metrics.gate_metrics(gate_results),
        "retrieval": metrics.retrieval_metrics(ranks),
        "pipeline": metrics.pipeline_metrics(pipeline_results),
        "latency": metrics.latency_summary(latencies),
        "sweep": sweep,
        "max_wrong_rate": args.max_wrong_rate,
        "recommended_threshold": metrics.choose_threshold(sweep, args.max_wrong_rate),
        "retrieval_misses": misses[:MAX_MISSES_LISTED],
    }


def main_cli(argv=None) -> int:
    args = parse_args(argv)
    result = run(args)

    markdown = report_module.render_markdown(result)
    print("\n" + markdown)

    args.output_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out_path = args.output_dir / f"eval-{stamp}.json"
    out_path.write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(f"Raw results written to {out_path}")

    if args.update_docs:
        report_module.update_docs(DOCS_FILE, markdown)
        print(f"Updated {DOCS_FILE}")
    return 0


if __name__ == "__main__":
    sys.exit(main_cli())
