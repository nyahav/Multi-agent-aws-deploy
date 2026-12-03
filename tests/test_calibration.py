"""Offline tests for the held-out threshold calibration (evaluation/calibration.py)."""

import pytest

from app import main
from evaluation import calibration
from evaluation.golden import load_golden_set

GOLDEN = load_golden_set("evaluation/golden_set.jsonl")


def production_route(threshold, margin=0.05, attempts=2):
    """The real routing policy bound to a threshold."""
    def route(state):
        saved = main.KB_CONFIDENCE_THRESHOLD, main.NEGATIVE_SENTIMENT_MARGIN, main.KB_MAX_RETRIEVAL_ATTEMPTS
        main.KB_CONFIDENCE_THRESHOLD, main.NEGATIVE_SENTIMENT_MARGIN, main.KB_MAX_RETRIEVAL_ATTEMPTS = threshold, margin, attempts
        try:
            return main.route_after_retrieval(state)
        finally:
            main.KB_CONFIDENCE_THRESHOLD, main.NEGATIVE_SENTIMENT_MARGIN, main.KB_MAX_RETRIEVAL_ATTEMPTS = saved
    return route


def record(first, second=0.0, category="in_kb", expected="faq_1.txt", first_source="s3://b/faq_1.txt",
           second_source="s3://b/faq_1.txt", sentiment="NEUTRAL", rewrite_ok=True):
    return {"id": "x", "category": category, "expected_source": expected, "first_score": first,
            "first_source": first_source, "sentiment": sentiment, "rewrite_ok": rewrite_ok,
            "second_score": second, "second_source": second_source}


# ---- split -----------------------------------------------------------------

def test_split_is_deterministic_and_covers_every_question_once():
    tune, held = calibration.split_golden(GOLDEN)
    again = calibration.split_golden(GOLDEN)

    assert (tune, held) == again
    ids = [i["id"] for i in tune] + [i["id"] for i in held]
    expected = [i["id"] for i in GOLDEN if i["category"] != "off_topic"]
    assert sorted(ids) == sorted(expected)
    assert len(ids) == len(set(ids))


def test_split_never_separates_questions_about_the_same_faq():
    tune, held = calibration.split_golden(GOLDEN)

    tune_faqs = {i["expected_source"] for i in tune if i["category"] == "in_kb"}
    held_faqs = {i["expected_source"] for i in held if i["category"] == "in_kb"}

    assert tune_faqs and held_faqs
    assert tune_faqs.isdisjoint(held_faqs)


def test_split_is_roughly_seventy_thirty_in_both_categories():
    tune, held = calibration.split_golden(GOLDEN)

    for category in ("in_kb", "not_in_kb"):
        t = sum(1 for i in tune if i["category"] == category)
        h = sum(1 for i in held if i["category"] == category)
        assert 0.6 <= t / (t + h) <= 0.8, (category, t, h)


# ---- replay ----------------------------------------------------------------

def test_confident_first_retrieval_answers_without_a_rewrite():
    outcome = calibration.replay_outcome(record(0.80), production_route(0.75))

    assert outcome == {"answered": True, "source": "s3://b/faq_1.txt", "attempts": 1}


def test_rewrite_rescues_a_weak_first_retrieval_and_keeps_the_better_source():
    rec = record(0.60, second=0.85, second_source="s3://b/faq_2.txt")

    outcome = calibration.replay_outcome(rec, production_route(0.75))

    assert outcome == {"answered": True, "source": "s3://b/faq_2.txt", "attempts": 2}


def test_rewrite_that_does_not_improve_keeps_the_first_result_and_escalates():
    rec = record(0.60, second=0.55, second_source="s3://b/faq_9.txt")

    outcome = calibration.replay_outcome(rec, production_route(0.75))

    assert outcome["answered"] is False
    assert outcome["source"] == "s3://b/faq_1.txt"


def test_negative_sentiment_needs_a_higher_score_and_gets_no_retry():
    rec = record(0.77, second=0.95, sentiment="NEGATIVE")  # 0.77 < 0.75 + 0.05

    outcome = calibration.replay_outcome(rec, production_route(0.75))

    assert outcome == {"answered": False, "source": "s3://b/faq_1.txt", "attempts": 1}


def test_failed_rewrite_escalates():
    outcome = calibration.replay_outcome(record(0.60, rewrite_ok=False), production_route(0.75))

    assert outcome["answered"] is False and outcome["attempts"] == 1


def test_disabling_the_rewrite_escalates_what_it_would_have_rescued():
    rec = record(0.60, second=0.85)

    assert calibration.replay_outcome(rec, production_route(0.75), use_rewrite=False)["answered"] is False


# ---- scoring ---------------------------------------------------------------

def test_score_counts_correct_wrong_escalated_and_leaked():
    records = [
        record(0.90),                                              # in_kb, correct
        record(0.90, first_source="s3://b/faq_7.txt"),             # in_kb, answered from the wrong FAQ
        record(0.40, second=0.40),                                 # in_kb, escalated
        record(0.90, category="not_in_kb", expected=None),         # not_in_kb answered: wrong
        record(0.40, second=0.40, category="not_in_kb", expected=None),  # not_in_kb escalated: right
    ]

    s = calibration.score(records, production_route(0.75))

    assert (s["in_kb"], s["not_in_kb"]) == (3, 2)
    assert s["correct_answers"] == 1
    assert s["wrong_answers"] == 2 and s["wrong_in_kb"] == 1 and s["not_in_kb_answered"] == 1
    assert s["wrong_rate"] == pytest.approx(2 / 5)
    assert s["in_kb_answered_correctly"] == pytest.approx(1 / 3)
    assert s["in_kb_escalated"] == pytest.approx(1 / 3)
    assert s["not_in_kb_leak_rate"] == pytest.approx(1 / 2)


def test_score_of_nothing_is_zero_not_an_error():
    assert calibration.score([], production_route(0.75))["wrong_rate"] == 0.0


def test_wilson_interval_is_sane():
    low, high = calibration.wilson(5, 10)
    assert low < 0.5 < high
    assert calibration.wilson(0, 0) == (0.0, 0.0)
    assert calibration.wilson(10, 10)[1] == pytest.approx(1.0)
    assert calibration.wilson(0, 10)[0] == pytest.approx(0.0)


# ---- threshold choice ------------------------------------------------------

def _rows():
    return [
        {"threshold": 0.60, "wrong_rate": 0.20, "in_kb_answered_correctly": 0.90},
        {"threshold": 0.65, "wrong_rate": 0.05, "in_kb_answered_correctly": 0.70},
        {"threshold": 0.70, "wrong_rate": 0.04, "in_kb_answered_correctly": 0.70},
        {"threshold": 0.75, "wrong_rate": 0.00, "in_kb_answered_correctly": 0.40},
    ]


def test_choose_takes_the_most_coverage_within_the_wrong_answer_cap_and_breaks_ties_upward():
    assert calibration.choose_threshold(_rows(), 0.05) == 0.70


def test_choose_returns_none_when_nothing_meets_the_cap():
    assert calibration.choose_threshold([{"threshold": 0.5, "wrong_rate": 0.3, "in_kb_answered_correctly": 1.0}], 0.05) is None
