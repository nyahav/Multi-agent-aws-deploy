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
_Not yet recorded. Run `python evaluation/run_eval.py --update-docs` against a deployed
Knowledge Base to fill this in. No numbers are quoted until they have been measured._
<!-- RESULTS:END -->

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
