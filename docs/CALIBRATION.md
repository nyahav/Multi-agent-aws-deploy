# How the confidence threshold was chosen (0.70)

A worked example of tuning a retrieval-confidence threshold by trial and error, with the
mistakes left in. Written as interview prep: it says what the problem was, which tests were run,
what each one showed, and why the final value is 0.70.

**Where things are**

| What | Where |
| :--- | :--- |
| This story | `docs/CALIBRATION.md` |
| Full tables from the evaluation and calibration runs | `docs/EVALUATION.md` (sections *Results* and *Threshold calibration*) |
| The labelled questions (105) | `evaluation/golden_set.jsonl` |
| Evaluation runner (retrieval, routing, domain gate) | `evaluation/run_eval.py` |
| Calibration: split, replay, scoring, threshold choice | `evaluation/calibration.py` and `evaluation/calibrate.py` |
| Tests for the calibration logic | `tests/test_calibration.py` |
| The setting itself | `KB_CONFIDENCE_THRESHOLD` in `app/config.py`, `.env.example`, `helm/.../values.yaml` |
| The query-rewrite prompt that turned out to matter | `REWRITE_SYSTEM_PROMPT` in `app/main.py` |

---

## The 30-second answer

> The system answers a question automatically only if the retrieved FAQ scores above a threshold,
> otherwise it escalates to a human. I didn't pick the threshold by feel. I measured it on a
> hand-labelled set of 105 questions. The first run showed the default (0.75) escalated almost
> half of the questions it could have answered. A naive fix was to read the best threshold off
> the same questions, but that is optimistic, so I split the data and chose the threshold on 70%
> and checked it on the 30% it had never seen. That check exposed a real bug: the query-rewrite
> step added the platform's name to every query, which pushed out-of-scope questions over the
> threshold. After fixing the prompt and recalibrating, 0.70 answered 68% of answerable questions
> on held-out data, with one wrong answer in 26 questions. The sample is small, so I report
> intervals and call it measured on a small set, not proven.

---

## What the system does (one paragraph of context)

`POST /ask` retrieves the best-matching FAQ from a Bedrock Knowledge Base (Titan embeddings,
S3 Vectors) and gets a similarity **score**. If the score is at or above `KB_CONFIDENCE_THRESHOLD`
(plus a margin for upset customers), an LLM writes the answer from that FAQ. If not, the query is
rewritten once by an LLM and retrieved again; if it is still below the threshold, the question is
escalated to a human. So the threshold is a dial between two errors:

* too **high**: answerable questions go to a human (cost: slow, expensive, but safe);
* too **low**: unanswerable questions get a confident-looking wrong answer (cost: wrong information
  for a customer, which is the worse error).

---

## The trials, in order

### Trial 1: measure the default (0.75) on all 105 questions

* **Test:** `evaluation/run_eval.py`, the full golden set: 68 questions an FAQ answers (`in_kb`),
  22 on-topic questions no FAQ covers (`not_in_kb`), 15 off-topic (`off_topic`).
* **Retrieval was fine:** the right FAQ was the top hit for 94.1% of in-KB questions, top 3 for
  98.5%, top 5 for 100% (MRR 0.967).
* **Routing was not:** only 54.4% of answerable questions were answered automatically (45.6%
  escalated), and 7.8% of all questions got a wrong answer.
* **A concrete symptom:** "How do I reset my password?" matches `faq_22` almost word for word but
  scored only **0.65**, below 0.75, so it went to a human.
* **Conclusion:** retrieval works, but the *score scale* of this vector store is lower than the
  0.75 the default assumed, so the default is too strict. The built-in sweep suggested 0.70.

> **Mistake avoided here.** That 0.70 suggestion was computed on the same questions it was
> measured on. A threshold tuned on its own test data always looks better than it is, so I did
> not adopt it.

### Trial 2: a separate problem, found on the way (the guardrail)

While testing the human-review loop, a valid answer was replaced by the fallback message. Replaying
the call with the trace on showed the guardrail's *grounding* check scored 0.34 against a threshold
of 0.3. Short human-written FAQs give the check little text to compare against, so some wordings
fall just below 0.3. I lowered the grounding threshold to 0.2 and left relevance at 0.3. This is a
different dial from the retrieval threshold; it is mentioned because both are "a threshold sitting
at the edge of a score distribution".

### Trial 3: hold out data (the honest test)

* **Method (`evaluation/calibrate.py`):**
  1. Record, once per question, what the real system sees: the first retrieval score, the
     sentiment, and the retrieval after the rewrite. (No more AWS calls after this.)
  2. **Replay the production routing code** (`route_after_retrieval`) over those recordings for
     every candidate threshold, so the numbers match what the service would do.
  3. **Split 70/30**, deterministic, 64 questions for tuning and 26 held out. All questions about one
     FAQ stay on the same side, otherwise a paraphrase in the held-out set would have a near twin in
     the tuning set and leak information.
  4. Choose the threshold on the tuning set only, by a stated rule: the most answerable questions
     answered correctly, with at most 5% wrong answers overall. Ties go to the higher (safer)
     threshold. Then report on the held-out set.
* **Result with the original rewrite prompt:** the rule picked **0.85**. Held-out numbers:

  | Setting | In-KB answered correctly | Wrong answers | Not-in-KB answered |
  | :--- | ---: | ---: | ---: |
  | default 0.75, with rewrite | 47.4% | 7.7% | 28.6% |
  | 0.85, with rewrite | 31.6% | 0.0% | 0.0% |
  | 0.75, rewrite switched off | 26.3% | 0.0% | 0.0% |

* **Why this was unsatisfying:** a threshold of 0.85 is safe but automates only about a third of the
  answerable questions. It looked like no threshold could separate good from bad. The score
  distributions overlapped: with the old rewrite prompt, 45% of the unanswerable questions scored
  0.70 or higher, against 84% of the answerable ones.

### Trial 4: find the cause (the rewrite step)

The pattern was in the wrong answers: they came from out-of-scope questions answered **after a
rewrite**. With the rewrite on, 46.7% of the tuning set's unanswerable questions got answered at
0.75; with it off, none did. Reading the rewritten queries showed the cause: the rewrite prompt told
the model to write a search query *for the FAQ of Example Trade*, so it appended "Example Trade" to
everything. Every FAQ mentions the platform, so even an off-topic question such as "Do you offer
futures trading" looked relevant (score 0.84).

So the rewrite helped coverage but also inflated scores for the wrong questions. The fix was to the
**prompt**, not the threshold.

### Trial 5: fix the cause, recalibrate

* **Change:** `REWRITE_SYSTEM_PROMPT` now says to use only words from the customer's message, and
  not to add the company or platform name or any topic the customer did not mention.
* **Effect on the scores (all 90 answerable and unanswerable questions, best of the two attempts):**

  | Rewrite prompt | Answerable: median / share at or above 0.70 | Unanswerable: median / share at or above 0.70 / at or above 0.75 |
  | :--- | :--- | :--- |
  | Old (adds the platform name) | 0.80 / 84% | 0.69 / 45% / 41% |
  | New (no added words) | 0.73 / 74% | 0.64 / 14% / 0% |

  Both groups scored lower, and that is the point to explain: the old prompt inflated *everything*, and
  inflated the unanswerable questions most. Now far fewer unanswerable questions clear the bar
  (45% down to 14% at 0.70, 41% down to 0% at 0.75), at the price of fewer answerable ones clearing it
  too (84% down to 74% at 0.70). A few individual examples: "Can I trade options" went from 0.83 to 0.67,
  "Do you offer futures trading" from 0.84 to 0.65.
* **The rewrite is now safe to keep on.** At 0.70 on the tuning set, unanswerable questions leak the
  same with the rewrite (13.3%) as without it (13.3%), while answerable ones answered correctly rise
  from 63.3% to 69.4%. Before the fix, at 0.75, the rewrite leaked 46.7% against 0% without it.
* **Re-ran the same calibration** (same split, same rule). Tuning-set sweep:

  | Threshold | In-KB answered correctly | Wrong answers | Not-in-KB answered |
  | ---: | ---: | ---: | ---: |
  | 0.65 | 85.7% | 12.5% | 46.7% |
  | **0.70** | **69.4%** | **4.7%** | **13.3%** |
  | 0.75 | 38.8% | 0.0% | 0.0% |
  | 0.80 | 22.4% | 0.0% | 0.0% |

  The rule picks the highest coverage with at most 5% wrong: **0.70**.
* **Held-out check of 0.70 (26 questions it never saw):**

  | Setting | In-KB answered correctly | Wrong answers (all questions) | Not-in-KB answered |
  | :--- | ---: | ---: | ---: |
  | **0.70, with rewrite** | **68.4%** (95% CI 46–85%) | **3.8%** (1–19%) | 14.3% |
  | 0.70, rewrite off | 47.4% | 3.8% | 14.3% |
  | 0.75, with rewrite | 26.3% | 0.0% | 0.0% |

### Before and after, on the full 105-question run

Same questions, same Knowledge Base, same code except the rewrite prompt and the threshold.
These numbers include the questions the threshold was tuned on, so they are optimistic: quote the
held-out table above, and use this one to show the size of the change.

| Metric | Before (0.75, old rewrite prompt) | After (0.70, new rewrite prompt) |
| :--- | ---: | ---: |
| In-KB answered correctly | 54.4% | 69.1% |
| In-KB escalated to a human | 45.6% | 29.4% |
| Not-in-KB correctly escalated | 68.2% | 86.4% |
| Wrong answers (share of all questions) | 7.8% | 4.4% |
| Not-in-KB answered only after a rewrite | 7 | 0 |
| Retrieval hit@1 / hit@3 | 94.1% / 98.5% | 94.1% / 98.5% (unchanged, as it should be) |

Retrieval did not change because the original query is retrieved first; only the routing changed.

One thing to know if asked: the domain gate (an LLM yes/no check) is not perfectly repeatable. Its
false-reject rate was 6.7% in the first run and 4.4% in the last, and one on-topic question that
passed in an evaluation run was refused later in a manual test. Treat it as roughly 4 to 7% false
rejects, not a fixed number.

---

## Why 0.70, in one paragraph

0.70 is the highest-coverage threshold whose wrong-answer rate stayed within 5% on the tuning data,
and the held-out questions agreed: 68% of answerable questions automated, one wrong answer out of 26.
Going higher (0.75) cuts the wrong answers to zero in this sample but automates only about a quarter
of answerable questions, so most of the value of the system is lost. Going lower (0.65) lets nearly
half of the unanswerable questions through. The remaining weakness is the unanswerable question
that still scores around 0.70 (1 of 7 held-out), and that is what the human-review loop and the
guardrail are there for.

The biggest improvement did **not** come from the threshold. It came from finding that the rewrite
prompt was inflating scores. The same threshold search gave 0.85 before the fix and 0.70 after it.

---

## What an interviewer might challenge (and honest answers)

**"26 held-out questions is tiny."** Yes. That is why the tables carry 95% Wilson intervals: 0% wrong
really means "between 0% and 13%", and 3.8% wrong means "1 to 19%". I don't claim a precise
accuracy; I claim that the method avoids the usual overfitting and that the direction is clear.
The next step is more questions, ideally real anonymised customer questions.

**"You tuned on the test set at first."** The first suggestion (0.70) was in-sample and I did not use
it. The reported numbers come from a split in which the threshold was chosen without seeing the
held-out part.

**"But you also changed the prompt after seeing the held-out result."** True, and worth saying. The
prompt change was driven by a diagnosis (reading the rewritten queries), not by chasing the
held-out number, and it was verified on the tuning set as well. Still, the held-out set has now
informed two decisions, so it is slightly used up. An honest next step is a fresh set of questions
for a final check.

**"How do you know it's not just the sample?"** I don't, fully. Two things support it: the
mechanism (the rewrite visibly added the platform name, and removing that changed the scores in the
expected direction) and the fact that tuning and held-out results agree (69% vs 68% coverage, 4.7%
vs 3.8% wrong).

**"Wrong answers 3.8% is still not zero."** Correct. 0.70 is a trade-off: it accepts that about one
in seven unanswerable questions may be answered. The cost of the alternative is that three quarters
of answerable questions go to a human. Negative-sentiment customers are held to 0.05 higher, and
answers are generated only from the retrieved FAQ under a guardrail with a grounding check. For a
use case where a wrong answer is expensive, raise the threshold to 0.75 or 0.80.

**"Does this measure answer quality?"** No. It measures whether the right FAQ was retrieved and
whether the system answered or escalated. Whether the *generated text* is faithful to the FAQ is a
separate question (the guardrail's grounding check helps, but I have not measured it end to end).

**"Why not a smarter confidence signal?"** The score alone overlaps between answerable and
unanswerable questions (best-of-two medians 0.73 vs 0.64; 14% of unanswerable questions still score
0.70 or higher). Options not tried: a reranker, the gap between the top
two hits, or an LLM check that the FAQ really answers the question. They are the natural next steps
if this threshold is not good enough.

---

## How to reproduce

```bash
# Needs AWS credentials, a deployed Knowledge Base and the variables from .env.example.
python evaluation/run_eval.py --update-docs          # full evaluation (about 7 minutes)
python evaluation/calibrate.py --update-docs         # collect observations and calibrate (about 6 minutes)
python evaluation/calibrate.py --reuse --update-docs # recalibrate from cached observations, no AWS calls
python -m pytest tests/test_calibration.py -q        # offline tests of the split, replay and threshold choice
```

The split is deterministic (a stable hash), so the same questions are held out every time.
The cached observations are written to `evaluation/results/` (git-ignored).
