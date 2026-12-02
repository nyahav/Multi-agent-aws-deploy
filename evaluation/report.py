"""Rendering evaluation results as Markdown, and writing them into the docs."""

from pathlib import Path
from typing import Optional

START_MARKER = "<!-- RESULTS:START -->"
END_MARKER = "<!-- RESULTS:END -->"


def pct(value: Optional[float], digits: int = 1) -> str:
    return "n/a" if value is None else f"{value * 100:.{digits}f}%"


def _secs(value: float) -> str:
    return f"{value:.2f}s"


def render_markdown(report: dict) -> str:
    cfg = report["config"]
    gate = report["gate"]
    retrieval = report["retrieval"]
    pipeline = report["pipeline"]
    latency = report["latency"]
    recommended = report.get("recommended_threshold")

    lines = [
        f"_Generated {report['generated_at']} from {cfg['questions']} questions "
        f"({cfg['in_kb']} in_kb, {cfg['not_in_kb']} not_in_kb, {cfg['off_topic']} off_topic); "
        f"{report['errors']} skipped because of AWS errors._",
        "",
        "Configuration under test: "
        f"threshold `{cfg['threshold']}`, max retrieval attempts `{cfg['max_attempts']}`, "
        f"negative-sentiment margin `{cfg['negative_margin']}`, top-k `{cfg['num_results']}`, "
        f"sentiment {'on' if cfg['sentiment'] else 'off (neutral)'}.",
        "",
        "### Retrieval (in_kb questions, original query)",
        "",
        "| Metric | Value |",
        "| :--- | ---: |",
        f"| Questions | {retrieval['n']} |",
        f"| hit@1 | {pct(retrieval['hit@1'])} |",
        f"| hit@3 | {pct(retrieval['hit@3'])} |",
        f"| hit@5 | {pct(retrieval['hit@5'])} |",
        f"| MRR | {retrieval['mrr']:.3f} |",
        "",
        "### Routing policy (answer, rewrite and retry, or escalate)",
        "",
        "| Metric | Value |",
        "| :--- | ---: |",
        f"| in_kb answered correctly | {pct(pipeline['in_kb_answered_correctly'])} |",
        f"| in_kb escalated to a human | {pct(pipeline['in_kb_escalated'])} |",
        f"| not_in_kb correctly escalated | {pct(pipeline['not_in_kb_escalated'])} |",
        f"| Wrong answers (share of all questions) | {pct(pipeline['wrong_answer_rate'])} |",
        f"| Questions that used a query rewrite | {pct(pipeline['rewrite_rate'])} |",
        f"| Rewrite rescue rate (first attempt missed, answered correctly after) | {pct(pipeline['rewrite_rescue_rate'])} |",
        f"| not_in_kb answered only after a rewrite | {pipeline['false_answers_after_rewrite']} |",
        "",
        f"Latency of retrieval, sentiment and routing (excludes answer generation): "
        f"mean {_secs(latency['mean'])}, p50 {_secs(latency['p50'])}, "
        f"p95 {_secs(latency['p95'])}, max {_secs(latency['max'])}.",
        "",
        "### Domain gate",
        "",
        "| Metric | Value |",
        "| :--- | ---: |",
        f"| Accuracy | {pct(gate['accuracy'])} |",
        f"| False rejects (in-scope question refused) | {pct(gate['false_reject_rate'])} |",
        f"| False accepts (off-topic question allowed) | {pct(gate['false_accept_rate'])} |",
        f"| Classifier errors | {gate['errors']} |",
        "",
        "### Confidence threshold sweep (first retrieval, neutral sentiment)",
        "",
        "| Threshold | Answered | Coverage | Wrong answers | Precision | Escalated | F1 |",
        "| ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for row in report["sweep"]:
        marker = " **<**" if recommended and row["threshold"] == recommended["threshold"] else ""
        lines.append(
            f"| {row['threshold']:.2f}{marker} | {pct(row['answered_rate'])} | {pct(row['coverage'])} | "
            f"{pct(row['wrong_answer_rate'])} | {pct(row['precision'])} | "
            f"{pct(row['escalation_rate'])} | {row['f1']:.3f} |"
        )
    lines.append("")
    if recommended:
        lines.append(
            f"Suggested threshold: **{recommended['threshold']:.2f}** "
            f"(coverage {pct(recommended['coverage'])}, wrong answers {pct(recommended['wrong_answer_rate'])}). "
            f"Rule: highest coverage with at most {pct(report['max_wrong_rate'])} wrong answers."
        )
        lines.append("")

    misses = report.get("retrieval_misses", [])
    if misses:
        lines += [
            "### Retrieval misses (expected FAQ was not the top hit)",
            "",
            "| Id | Question | Expected | Rank | Top hit |",
            "| :--- | :--- | :--- | ---: | :--- |",
        ]
        for miss in misses:
            lines.append(
                f"| {miss['id']} | {miss['question']} | {miss['expected']} | "
                f"{miss['rank'] if miss['rank'] else 'not retrieved'} | {miss['top']} |"
            )
        lines.append("")

    return "\n".join(lines).rstrip() + "\n"


def update_docs(path: Path, markdown: str) -> None:
    """Replace the block between the RESULTS markers in a Markdown file."""
    text = Path(path).read_text(encoding="utf-8")
    if START_MARKER not in text or END_MARKER not in text:
        raise ValueError(f"{path} has no {START_MARKER} / {END_MARKER} markers")
    head, rest = text.split(START_MARKER, 1)
    _, tail = rest.split(END_MARKER, 1)
    Path(path).write_text(f"{head}{START_MARKER}\n\n{markdown}\n{END_MARKER}{tail}", encoding="utf-8")
