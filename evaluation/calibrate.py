"""Choose the confidence threshold on a tuning split and report it on a held-out split.

Calls real AWS (Knowledge Base retrieval, Bedrock for the query rewrite, Comprehend) once
per question, caches the observations, then replays the production routing policy offline
for every candidate threshold. See evaluation/calibration.py for the method.

Usage::

    python evaluation/calibrate.py                  # collect from AWS, then report
    python evaluation/calibrate.py --reuse          # report from the cached observations
    python evaluation/calibrate.py --update-docs    # also write docs/EVALUATION.md
"""

import argparse
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from evaluation import calibration, metrics  # noqa: E402
from evaluation.golden import load_golden_set  # noqa: E402

DEFAULT_GOLDEN = ROOT / "evaluation" / "golden_set.jsonl"
CACHE = ROOT / "evaluation" / "results" / "calibration-observations.json"
DOCS_FILE = ROOT / "docs" / "EVALUATION.md"
THRESHOLDS = [round(0.50 + 0.05 * step, 2) for step in range(10)]  # 0.50 .. 0.95
START, END = "<!-- CALIBRATION:START -->", "<!-- CALIBRATION:END -->"


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--golden", type=Path, default=DEFAULT_GOLDEN)
    parser.add_argument("--reuse", action="store_true", help="use the cached observations instead of calling AWS")
    parser.add_argument("--max-wrong-rate", type=float, default=0.05, help="cap on wrong answers (default 0.05)")
    parser.add_argument("--update-docs", action="store_true", help="write the report into docs/EVALUATION.md")
    return parser.parse_args(argv)


def collect(items, main) -> list:
    """One observation per in_kb / not_in_kb question: first retrieval, sentiment, rewrite retrieval."""
    records = []
    questions = [i for i in items if i["category"] in ("in_kb", "not_in_kb")]
    for position, item in enumerate(questions, start=1):
        question = item["question"]
        print(f"[{position}/{len(questions)}] {item['id']} {item['category']}: {question[:60]}", flush=True)
        try:
            hits = main.retrieve(question)
            sentiment = main.sentiment_agent({"question": question})["sentiment"]
            rewrite = main.rewrite_query({"question": question, "search_query": question})
            second = main.retrieve(rewrite["search_query"]) if rewrite.get("rewrite_ok") else []
        except Exception as exc:  # AWS error: skip the question rather than record a wrong zero
            print(f"    skipped: {exc}", flush=True)
            continue
        records.append({
            "id": item["id"],
            "category": item["category"],
            "expected_source": item.get("expected_source"),
            "first_score": hits[0]["score"] if hits else 0.0,
            "first_source": hits[0]["source"] if hits else "",
            "sentiment": sentiment,
            "rewrite_ok": bool(rewrite.get("rewrite_ok")),
            "rewrite_query": rewrite.get("search_query", ""),
            "second_score": second[0]["score"] if second else 0.0,
            "second_source": second[0]["source"] if second else "",
        })
    return records


def make_route_factory(main):
    """Route function bound to the *production* policy with a given threshold."""
    def make(threshold: float):
        def route(state: dict) -> str:
            saved = main.KB_CONFIDENCE_THRESHOLD, main.KB_MAX_RETRIEVAL_ATTEMPTS
            main.KB_CONFIDENCE_THRESHOLD, main.KB_MAX_RETRIEVAL_ATTEMPTS = threshold, 2
            try:
                return main.route_after_retrieval(state)
            finally:
                main.KB_CONFIDENCE_THRESHOLD, main.KB_MAX_RETRIEVAL_ATTEMPTS = saved
        return route
    return make


def analyse(records, items, main, max_wrong_rate: float) -> dict:
    tune_items, held_items = calibration.split_golden(items)
    tune_ids = {i["id"] for i in tune_items}
    held_ids = {i["id"] for i in held_items}
    tune = [r for r in records if r["id"] in tune_ids]
    held = [r for r in records if r["id"] in held_ids]

    make = make_route_factory(main)
    rows = calibration.sweep(tune, THRESHOLDS, make)
    chosen = calibration.choose_threshold(rows, max_wrong_rate)
    default = main.KB_CONFIDENCE_THRESHOLD

    held_rows = [(f"Production default {default:.2f}, with rewrite", calibration.score(held, make(default)))]
    if chosen is not None:
        held_rows.append((f"Chosen on tuning set {chosen:.2f}, with rewrite", calibration.score(held, make(chosen))))
        held_rows.append((f"Chosen {chosen:.2f}, no rewrite", calibration.score(held, make(chosen), use_rewrite=False)))
    held_rows.append((f"Default {default:.2f}, no rewrite", calibration.score(held, make(default), use_rewrite=False)))

    return {
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
        "max_wrong_rate": max_wrong_rate,
        "tune_size": calibration.score(tune, make(default)),
        "held_out_size": calibration.score(held, make(default)),
        "sweep": rows,
        "chosen_threshold": chosen,
        "held_out_rows": held_rows,
    }


def update_docs(markdown: str) -> None:
    text = DOCS_FILE.read_text(encoding="utf-8")
    if START not in text or END not in text:
        raise SystemExit(f"{DOCS_FILE} has no {START} ... {END} block")
    head, rest = text.split(START, 1)
    _, tail = rest.split(END, 1)
    DOCS_FILE.write_text(f"{head}{START}\n\n{markdown}\n{END}{tail}", encoding="utf-8")


def main_cli(argv=None) -> int:
    args = parse_args(argv)
    items = load_golden_set(args.golden)
    from app import main  # imported late so --help works without AWS configuration

    if args.reuse:
        records = json.loads(CACHE.read_text(encoding="utf-8"))
    else:
        records = collect(items, main)
        CACHE.parent.mkdir(parents=True, exist_ok=True)
        CACHE.write_text(json.dumps(records, indent=1), encoding="utf-8")
        print(f"Observations cached in {CACHE}")

    result = analyse(records, items, main, args.max_wrong_rate)
    markdown = calibration.render_markdown(result)
    print("\n" + markdown)
    if args.update_docs:
        update_docs(markdown)
        print(f"Updated {DOCS_FILE}")
    return 0


if __name__ == "__main__":
    sys.exit(main_cli())
