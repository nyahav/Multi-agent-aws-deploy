"""The evaluation harness's pure logic: metrics, golden-set validation and reporting.

Nothing here touches AWS. These tests also guard the golden set itself, so a typo in
an expected_source cannot silently corrupt an evaluation run.
"""

import json
from pathlib import Path

import pytest

from evaluation import metrics
from evaluation.golden import load_golden_set, validate_golden_set
from evaluation.report import END_MARKER, START_MARKER, render_markdown, update_docs

ROOT = Path(__file__).resolve().parent.parent
GOLDEN = ROOT / "evaluation" / "golden_set.jsonl"
FAQ_DIR = ROOT / "data" / "faqs"
# FAQ 25 describes an unrelated company; it is intentionally not asked about.
FAQS_WITHOUT_QUESTIONS = {"faq_25.txt"}


# --------------------------------------------------------------------------
# Retrieval metrics
# --------------------------------------------------------------------------

def test_basename_and_rank_of():
    assert metrics.basename("s3://bucket/faq_3.txt") == "faq_3.txt"
    assert metrics.basename("faq_3.txt") == "faq_3.txt"
    assert metrics.basename("") == ""
    ranked = ["s3://b/faq_9.txt", "s3://b/faq_3.txt"]
    assert metrics.rank_of("faq_3.txt", ranked) == 2
    assert metrics.rank_of("faq_1.txt", ranked) is None


def test_retrieval_metrics():
    result = metrics.retrieval_metrics([1, 2, None, 3])
    assert result["n"] == 4
    assert result["hit@1"] == pytest.approx(0.25)
    assert result["hit@3"] == pytest.approx(0.75)
    assert result["hit@5"] == pytest.approx(0.75)
    assert result["mrr"] == pytest.approx((1 + 1 / 2 + 1 / 3) / 4)


def test_retrieval_metrics_of_nothing_is_zero_not_an_error():
    result = metrics.retrieval_metrics([])
    assert result["n"] == 0 and result["hit@1"] == 0.0 and result["mrr"] == 0.0


def test_percentile_and_latency_summary():
    values = list(range(1, 11))
    assert metrics.percentile(values, 50) == 5
    assert metrics.percentile(values, 95) == 10
    assert metrics.percentile([], 95) == 0.0
    summary = metrics.latency_summary(values)
    assert summary["mean"] == pytest.approx(5.5) and summary["max"] == 10
    assert metrics.latency_summary([])["p95"] == 0.0


# --------------------------------------------------------------------------
# Threshold sweep
# --------------------------------------------------------------------------

SWEEP_ITEMS = [
    {"category": "in_kb", "score": 0.90, "correct": True},
    {"category": "in_kb", "score": 0.80, "correct": False},   # retrieved the wrong FAQ
    {"category": "not_in_kb", "score": 0.60, "correct": False},
    {"category": "in_kb", "score": 0.40, "correct": True},    # right FAQ, low score
]


def test_threshold_sweep_rows():
    low, mid, high = metrics.threshold_sweep(SWEEP_ITEMS, [0.5, 0.7, 0.95])

    # 0.5: answers the first three; one is correct, two are wrong.
    assert low["answered_rate"] == pytest.approx(0.75)
    assert low["wrong_answer_rate"] == pytest.approx(0.5)
    assert low["precision"] == pytest.approx(1 / 3)
    assert low["coverage"] == pytest.approx(1 / 3)
    assert low["escalation_rate"] == pytest.approx(0.25)

    # 0.7: answers two; one correct.
    assert mid["wrong_answer_rate"] == pytest.approx(0.25)
    assert mid["precision"] == pytest.approx(0.5)
    assert mid["f1"] == pytest.approx(2 * 0.5 * (1 / 3) / (0.5 + 1 / 3))

    # 0.95: answers nothing; precision is undefined, not 0 or 1.
    assert high["answered_rate"] == 0.0
    assert high["precision"] is None
    assert high["escalation_rate"] == pytest.approx(1.0)
    assert high["f1"] == 0.0


def test_choose_threshold_prefers_coverage_within_the_wrong_answer_cap():
    rows = metrics.threshold_sweep(SWEEP_ITEMS, [0.5, 0.7, 0.95])
    assert metrics.choose_threshold(rows, max_wrong_rate=0.30)["threshold"] == 0.7
    assert metrics.choose_threshold(rows, max_wrong_rate=0.0)["threshold"] == 0.95


def test_choose_threshold_falls_back_to_best_f1_when_no_row_meets_the_cap():
    rows = metrics.threshold_sweep(SWEEP_ITEMS, [0.5, 0.7, 0.95])
    assert metrics.choose_threshold(rows, max_wrong_rate=-1)["threshold"] == 0.7
    assert metrics.choose_threshold([], 0.05) is None


# --------------------------------------------------------------------------
# Pipeline and gate metrics
# --------------------------------------------------------------------------

def _result(category, expected, answered, source, attempts, first):
    return {
        "category": category,
        "expected_source": expected,
        "answered": answered,
        "source": source,
        "attempts": attempts,
        "first_attempt_answered": first,
    }


def test_pipeline_metrics():
    results = [
        _result("in_kb", "faq_1.txt", True, "s3://b/faq_1.txt", 1, True),     # correct
        _result("in_kb", "faq_2.txt", True, "s3://b/faq_9.txt", 2, False),    # wrong FAQ
        _result("in_kb", "faq_3.txt", True, "s3://b/faq_3.txt", 2, False),    # rescued by rewrite
        _result("in_kb", "faq_4.txt", False, "", 2, False),                   # escalated
        _result("not_in_kb", None, False, "", 2, False),                      # correctly escalated
        _result("not_in_kb", None, True, "s3://b/faq_1.txt", 2, False),       # answered after rewrite
    ]
    out = metrics.pipeline_metrics(results)

    assert out["questions"] == 6
    assert out["in_kb_answered_correctly"] == pytest.approx(2 / 4)
    assert out["in_kb_escalated"] == pytest.approx(1 / 4)
    assert out["not_in_kb_escalated"] == pytest.approx(1 / 2)
    assert out["wrong_answer_rate"] == pytest.approx(2 / 6)
    assert out["rewrite_rate"] == pytest.approx(5 / 6)
    assert out["rewrite_rescue_rate"] == pytest.approx(1 / 3)  # 3 in_kb missed first; 1 rescued
    assert out["false_answers_after_rewrite"] == 1


def test_pipeline_metrics_without_data_do_not_divide_by_zero():
    out = metrics.pipeline_metrics([])
    assert out["in_kb_answered_correctly"] is None and out["wrong_answer_rate"] is None


def test_gate_metrics():
    results = [
        {"category": "in_kb", "verdict": True},        # right
        {"category": "not_in_kb", "verdict": False},   # false reject
        {"category": "off_topic", "verdict": False},   # right
        {"category": "off_topic", "verdict": True},    # false accept
        {"category": "off_topic", "verdict": None},    # classifier error
    ]
    out = metrics.gate_metrics(results)

    assert out["accuracy"] == pytest.approx(2 / 4)  # errors are excluded from accuracy
    assert out["false_reject_rate"] == pytest.approx(1 / 2)
    assert out["false_accept_rate"] == pytest.approx(1 / 3)
    assert out["errors"] == 1


# --------------------------------------------------------------------------
# Golden set
# --------------------------------------------------------------------------

def test_golden_set_is_valid_and_large_enough():
    items = load_golden_set(GOLDEN)
    by_category = {name: sum(1 for item in items if item["category"] == name)
                   for name in ("in_kb", "not_in_kb", "off_topic")}
    assert len(items) >= 100
    assert all(count >= 10 for count in by_category.values()), by_category


def test_every_expected_source_exists_and_every_faq_is_covered():
    items = load_golden_set(GOLDEN)
    faq_files = {path.name for path in FAQ_DIR.glob("faq_*.txt")}
    expected = {item["expected_source"] for item in items if item["category"] == "in_kb"}

    assert expected <= faq_files, f"unknown FAQ files referenced: {sorted(expected - faq_files)}"
    uncovered = faq_files - expected - FAQS_WITHOUT_QUESTIONS
    assert not uncovered, f"FAQs with no golden question: {sorted(uncovered)}"


@pytest.mark.parametrize(
    "items, message",
    [
        ([{"id": "a", "category": "in_kb", "question": "q"}], "need 'expected_source'"),
        ([{"id": "a", "category": "off_topic", "question": "q", "expected_source": "faq_1.txt"}], "only in_kb"),
        ([{"id": "a", "category": "weird", "question": "q"}], "category must be"),
        ([{"id": "a", "category": "off_topic", "question": ""}], "missing 'question'"),
        ([{"id": "a", "category": "off_topic", "question": "q"},
          {"id": "a", "category": "off_topic", "question": "r"}], "duplicate id"),
    ],
)
def test_validate_golden_set_rejects_malformed_entries(items, message):
    with pytest.raises(ValueError, match=message):
        validate_golden_set(items)


def test_load_golden_set_reports_the_line_of_invalid_json(tmp_path):
    path = tmp_path / "bad.jsonl"
    path.write_text('{"id": "a"}\nnot json\n', encoding="utf-8")
    with pytest.raises(ValueError, match="bad.jsonl:2"):
        load_golden_set(path)


# --------------------------------------------------------------------------
# Report
# --------------------------------------------------------------------------

def _report():
    rows = metrics.threshold_sweep(SWEEP_ITEMS, [0.5, 0.7, 0.95])
    return {
        "generated_at": "2026-01-01 00:00 UTC",
        "config": {"threshold": 0.75, "max_attempts": 2, "negative_margin": 0.05, "num_results": 5,
                   "sentiment": True, "questions": 4, "in_kb": 3, "not_in_kb": 1, "off_topic": 0},
        "errors": 0,
        "gate": metrics.gate_metrics([{"category": "in_kb", "verdict": True}]),
        "retrieval": metrics.retrieval_metrics([1, 2]),
        "pipeline": metrics.pipeline_metrics([_result("in_kb", "faq_1.txt", True, "s3://b/faq_1.txt", 1, True)]),
        "latency": metrics.latency_summary([0.5, 1.0]),
        "sweep": rows,
        "max_wrong_rate": 0.3,
        "recommended_threshold": metrics.choose_threshold(rows, 0.3),
        "retrieval_misses": [{"id": "q9", "question": "odd question", "expected": "faq_2.txt",
                              "rank": None, "top": "faq_9.txt"}],
    }


def test_render_markdown_contains_every_section():
    text = render_markdown(_report())
    for heading in ("### Retrieval", "### Routing policy", "### Domain gate",
                    "### Confidence threshold sweep", "### Retrieval misses"):
        assert heading in text
    assert "Suggested threshold: **0.70**" in text
    assert "not retrieved" in text
    assert "n/a" in text  # the undefined precision at 0.95


def test_update_docs_replaces_only_the_marked_block(tmp_path):
    doc = tmp_path / "EVALUATION.md"
    doc.write_text(f"# Title\n\nintro\n\n{START_MARKER}\nold results\n{END_MARKER}\n\nfooter\n", encoding="utf-8")

    update_docs(doc, "new results\n")
    text = doc.read_text(encoding="utf-8")

    assert "new results" in text and "old results" not in text
    assert text.startswith("# Title\n\nintro") and text.rstrip().endswith("footer")
    # Idempotent: a second update leaves exactly one marked block.
    update_docs(doc, "newer results\n")
    again = doc.read_text(encoding="utf-8")
    assert again.count(START_MARKER) == 1 and "newer results" in again and "new results" not in again


def test_update_docs_requires_markers(tmp_path):
    doc = tmp_path / "no_markers.md"
    doc.write_text("nothing here", encoding="utf-8")
    with pytest.raises(ValueError, match="markers"):
        update_docs(doc, "x")


def test_golden_set_file_is_json_lines():
    for line in GOLDEN.read_text(encoding="utf-8").splitlines():
        if line.strip():
            json.loads(line)  # raises on a malformed line
