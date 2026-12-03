# Evaluation

An offline harness in [`evaluation/`](../evaluation) measures the retrieval and routing
behaviour of the real workflow against a labelled question set. It exists so that
`KB_CONFIDENCE_THRESHOLD`, the corrective retry and the negative-sentiment margin are chosen
from data instead of by feel.

## What is measured

| Area | Metrics |
| :--- | :--- |
| Retrieval | hit@1, hit@3, hit@k and MRR on questions whose answer is in the knowledge base |
| Threshold | For each candidate threshold: coverage (answered automatically), wrong-answer rate, precision and F1 |
| Chosen threshold | The highest coverage whose wrong-answer rate stays within `--max-wrong-rate` (default 0.05); falls back to best F1 |
| Pipeline | End-to-end routing with retry and sentiment policy, including the **rewrite rescue rate** (questions that were below the threshold and recovered after the rewrite) |
| Domain gate | False accepts (off-topic let in) and false rejects (on-topic refused) |
| Latency | p50 and p95 of retrieval |

The pipeline run uses the production functions (`retrieve`, `knowledge_agent`,
`sentiment_agent`, `route_after_retrieval`, `rewrite_query`), so a policy change in `app/main.py`
changes the numbers without touching the harness. It never calls the answer generator or A2I.

## Golden set

[`evaluation/golden_set.jsonl`](../evaluation/golden_set.jsonl) has 105 questions:

* 68 `in_kb`: have an `expected_source` FAQ file. Includes negative-tone and informal or
  misspelled variants, tagged so they can be analysed separately.
* 22 `not_in_kb`: on-topic questions the FAQs do not answer. A confident answer to these is a
  wrong answer.
* 15 `off_topic`: should be refused by the domain gate.

`faq_25` is not covered because its content is outside the support domain; it is a data issue to
fix in the FAQ set. The set is validated by `tests/test_eval_metrics.py` (schema, duplicates and
coverage of every FAQ file).

## Running it

Needs AWS credentials, a deployed Knowledge Base and the same environment variables as the
service.

```powershell
python evaluation/run_eval.py
python evaluation/run_eval.py --limit 20 --skip-gate
python evaluation/run_eval.py --update-docs
```

Flags: `--golden`, `--limit`, `--max-wrong-rate`, `--no-sentiment`, `--skip-gate`,
`--output-dir`, `--update-docs`. A JSON result is written to `evaluation/results/`
(git-ignored). `--update-docs` replaces the block below with a rendered report.

The metric code itself is pure and unit-tested offline (`tests/test_eval_metrics.py`), so the
arithmetic is checked even without AWS.

## Results

<!-- RESULTS:START -->

_Generated 2026-12-03 19:04 UTC from 105 questions (68 in_kb, 22 not_in_kb, 15 off_topic); 0 skipped because of AWS errors._

Configuration under test: threshold `0.7`, max retrieval attempts `2`, negative-sentiment margin `0.05`, top-k `5`, sentiment on.

### Retrieval (in_kb questions, original query)

| Metric | Value |
| :--- | ---: |
| Questions | 68 |
| hit@1 | 94.1% |
| hit@3 | 98.5% |
| hit@5 | 100.0% |
| MRR | 0.967 |

### Routing policy (answer, rewrite and retry, or escalate)

| Metric | Value |
| :--- | ---: |
| in_kb answered correctly | 69.1% |
| in_kb escalated to a human | 29.4% |
| not_in_kb correctly escalated | 86.4% |
| Wrong answers (share of all questions) | 4.4% |
| Questions that used a query rewrite | 44.4% |
| Rewrite rescue rate (first attempt missed, answered correctly after) | 25.9% |
| not_in_kb answered only after a rewrite | 0 |

Latency of retrieval, sentiment and routing (excludes answer generation): mean 0.91s, p50 0.50s, p95 1.49s, max 6.55s.

### Domain gate

| Metric | Value |
| :--- | ---: |
| Accuracy | 96.2% |
| False rejects (in-scope question refused) | 4.4% |
| False accepts (off-topic question allowed) | 0.0% |
| Classifier errors | 1 |

### Confidence threshold sweep (first retrieval, neutral sentiment)

| Threshold | Answered | Coverage | Wrong answers | Precision | Escalated | F1 |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 0.50 | 100.0% | 94.1% | 28.9% | 71.1% | 0.0% | 0.810 |
| 0.55 | 98.9% | 94.1% | 27.8% | 71.9% | 1.1% | 0.815 |
| 0.60 | 92.2% | 94.1% | 21.1% | 77.1% | 7.8% | 0.848 |
| 0.65 | 76.7% | 86.8% | 11.1% | 85.5% | 23.3% | 0.861 |
| 0.70 **<** | 51.1% | 61.8% | 4.4% | 91.3% | 48.9% | 0.737 |
| 0.75 | 25.6% | 33.8% | 0.0% | 100.0% | 74.4% | 0.505 |
| 0.80 | 13.3% | 17.6% | 0.0% | 100.0% | 86.7% | 0.300 |
| 0.85 | 3.3% | 4.4% | 0.0% | 100.0% | 96.7% | 0.085 |
| 0.90 | 1.1% | 1.5% | 0.0% | 100.0% | 98.9% | 0.029 |
| 0.95 | 0.0% | 0.0% | 0.0% | n/a | 100.0% | 0.000 |

Suggested threshold: **0.70** (coverage 61.8%, wrong answers 4.4%). Rule: highest coverage with at most 5.0% wrong answers.

### Retrieval misses (expected FAQ was not the top hit)

| Id | Question | Expected | Rank | Top hit |
| :--- | :--- | :--- | ---: | :--- |
| q025 | What is the minimum portfolio value for a margin account? | faq_11.txt | 2 | faq_13.txt |
| q053 | How do I compare funds by management fee? | faq_26.txt | 2 | faq_12.txt |
| q055 | Is there an economic calendar and a stock screener? | faq_27.txt | 2 | faq_12.txt |
| q061 | Is there live chat in the app? | faq_30.txt | 4 | faq_12.txt |

<!-- RESULTS:END -->

## Threshold calibration (held-out)

The confidence threshold is chosen on one part of the golden set and measured on a part that
played no role in choosing it (`python evaluation/calibrate.py`). This is the section to quote.
The trial-and-error story behind the chosen value (0.70) is in [CALIBRATION.md](CALIBRATION.md).

<!-- CALIBRATION:START -->

_Generated 2026-12-03 18:58 UTC. Questions were split once: 64 for tuning (49 in_kb, 15 not_in_kb) and 26 held out (19 in_kb, 7 not_in_kb). All questions about one FAQ stay on the same side._

Rule: on the tuning set, the threshold with the most in-KB questions answered correctly while at most 5.0% of all questions get a wrong answer.

### Tuning set: threshold sweep (with the query rewrite)

| Threshold | In-KB answered correctly | In-KB escalated | Wrong answers | Not-in-KB answered |
| ---: | ---: | ---: | ---: | ---: |
| 0.50 | 93.9% | 0.0% | 28.1% | 100.0% |
| 0.55 | 93.9% | 0.0% | 26.6% | 93.3% |
| 0.60 | 91.8% | 2.0% | 26.6% | 93.3% |
| 0.65 | 85.7% | 12.2% | 12.5% | 46.7% |
| 0.70 **<** | 69.4% | 28.6% | 4.7% | 13.3% |
| 0.75 | 38.8% | 61.2% | 0.0% | 0.0% |
| 0.80 | 22.4% | 77.6% | 0.0% | 0.0% |
| 0.85 | 6.1% | 93.9% | 0.0% | 0.0% |
| 0.90 | 2.0% | 98.0% | 0.0% | 0.0% |
| 0.95 | 0.0% | 100.0% | 0.0% | 0.0% |

Chosen threshold: **0.7**.

### Held-out set: the numbers to quote

The held-out questions had no part in choosing the threshold. Intervals are 95% Wilson intervals and are wide: with this few questions a difference of a few points is noise.

| Setting | In-KB answered correctly | In-KB escalated | Wrong answers (all questions) | Not-in-KB answered | Used a rewrite |
| :--- | ---: | ---: | ---: | ---: | ---: |
| Production default 0.75, with rewrite | 26.3% (12–49%) | 73.7% | 0.0% (0–13%) | 0.0% | 80.8% |
| Chosen on tuning set 0.70, with rewrite | 68.4% (46–85%) | 31.6% | 3.8% (1–19%) | 14.3% | 61.5% |
| Chosen 0.70, no rewrite | 47.4% (27–68%) | 52.6% | 3.8% (1–19%) | 14.3% | 0.0% |
| Default 0.75, no rewrite | 26.3% (12–49%) | 73.7% | 0.0% (0–13%) | 0.0% | 0.0% |

<!-- CALIBRATION:END -->

## Caveats

* **Small set.** 105 questions give wide confidence intervals; a difference of one or two
  points is noise. Grow the set from real, anonymised questions.
* **Labels were written by hand** and assume one correct FAQ per question. Questions that two
  FAQs could answer are penalised unfairly.
* **Retrieval, not generation.** Whether the generated answer is faithful to the FAQ is not
  measured. That needs an LLM judge or human grading and is future work.
* **The threshold is tuned on this set,** so its numbers are optimistic. Keep a held-out split
  before treating the chosen value as final.
* Scores depend on the embedding model and chunking; re-run after changing either or after
  re-ingesting the FAQs.
