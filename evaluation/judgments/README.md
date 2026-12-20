# SCRUMIR-24 · Training and held-out retrieval judgments

**Preparation only.** All three teammates should agree on how to apply the
shared rubric using the fictional examples below. Ali judges T1–T4, Baraa
judges Q1–Q15 after the freeze, and Basel reviews the held-out query list
and annotates the temporal articles. Keep training and final evaluation
separate. Never tune on evaluation labels.

## Judge one query/article pair at a time

Read the supplied query, headline, full article, publication date and dateline.
Consider only nonblank query components. Use evidence about the same event
or subject across components. A rank, model prediction, Reuters label or
keyword occurrence alone cannot establish relevance.

| Grade | Decision |
| --- | --- |
| 0 · Irrelevant | The story does not address the request. Any overlap is incidental or unrelated. |
| 1 · Partly relevant | The article provides useful evidence for the request, but coverage is incomplete, indirect or conflicts with another requested component. |
| 2 · Fully relevant | The article directly addresses the request with clear evidence for every supplied component. |

- **Text.** Look for the requested subject or action, including paraphrases. A passing mention in an unrelated list is weak evidence. For a combined request, date or location alone cannot rescue an unrelated topic.
- **Time.** Compare the publication timestamp and dates of relevant events with the requested period. Resolve relative dates from the article date. Distinguish a retrospective from a current event. If publication and event dates suggest different grades, note which date supports the request and flag the row for review.
- **Place.** Check where the event happened or which place the story concerns. A city can support a country request. Use context to distinguish namesakes. A reporting dateline, company address or passing comparison alone may be incidental.
- **Uncertainty.** Do not guess a missing date or location. Record the specific ambiguity and leave the grade blank until adjudicated if no grade is defensible. Blank never means 0.

### Fictional calibration examples

| Requested components | Article evidence | Illustrative grade and reason |
| --- | --- | --- |
| Text only · rail strikes | Railway staff walk out over wages and halt trains. | 2. Direct topic match despite different wording. |
| Time only · January 1985 | A report published in January 1985 covers that day's events. | 2. No topic or location is required. |
| Place only · Portland, Oregon | A report about Portland, Maine describes a local election there. | 0. The name matches but the state conflicts. |
| Combined · rail strikes, January 1985, Spain | A February report describes a Spanish rail strike that began in February, with no January events. | 1. Subject and place match, but the period differs. |
| Same combined request | A January report on Spanish tourism lists rail fares without discussing a strike. | 0. The requested subject is absent. |

## Training first (Ali)

Use the existing training run under
`data/processed/retrieval_training/scrumir25audit/` with its 210 distinct
T1–T4 pairs. Verify its recorded index and gazetteer provenance before use.
`judgments.csv` is the complete blank master. The new full assignment
`Ali-all.csv` contains the same rows. The older 70-row files for each teammate
are preserved as historical assignments and should not be used as Ali's
complete assignment. If transferring the run to another computer, copy the
full master to a new `Ali-all.csv` only if that destination is absent.

If a genuinely new training run is required, use a fresh run name with
`python -m evaluation.training_tuning prepare --run <new_run>`. It exports the
full blank master and Ali's full assignment. Do not regenerate the existing
run simply to change ownership.

Ali labels all 210 pairs using the rubric above. Baraa reviews uncertain
cases and a small representative spot check. Preserve Ali's first pass
and save adjudicated grades in a separate `Ali-final.csv`. After the human
review is complete, run from the root with the project environment active:

```powershell
$training = "data/processed/retrieval_training/scrumir25audit"
python -m evaluation.training_tuning score --run scrumir25audit --judgments "$training/Ali-final.csv" --human-reviewed
```

The command validates the existing frozen run and complete grade set and
produces `scores.json` and `proposed_tuning_record.json`. Review the measured
training selection, apply the selected weights and scales in
`src/retrieval/ranking.py`, and save the matching approved record as
`evaluation/tuning_record.json`. Freeze those parameters before pooling
or judging Q1–Q15. Basel reviews the existing 15 evaluation tuples,
including the mandatory Q1–Q5, before pooling. Use the fixed tuples without
performance-based changes.

## Prepare final evaluation once, after the freeze (Baraa)

Baraa verifies the human T1–T4 scores, the team's selection, the frozen
ranking constants and the matching `evaluation/tuning_record.json`. Keep
the index stable. Run from the repository root in the project environment.
Choose an unused run directory. If the frozen run already exists, skip
the pool command and point `$run` at that run.

```powershell
$run = "data/processed/retrieval_eval/run01"
python -m evaluation.retrieval_eval pool --run-dir $run --tuning-record evaluation/tuning_record.json
python -m evaluation.distribute_judgments --run-dir $run
```

The distributor reads the original blank `judgments.csv` and verifies it
against the frozen rankings, pool, current query sets, tuning record and
raw article fields. It cannot certify the human origin of training evidence.
It rejects previews, altered or prefilled rows and existing assignment
directories. All pairs go to `assignments/Baraa.csv`; the actual size comes
from this frozen run. The previous 441-pair preview had no judgment template
and is excluded from final scoring. Outputs stay in the ignored run directory.

## Review and adjudicate

1. Ali receives the full T1–T4 assignment and Baraa receives the full
   Q1–Q15 assignment once the parameters are frozen. Keep rankings, pool
   provenance and scores hidden during the first pass. One article may
   require different grades for different queries.
2. Import UTF-8 CSV fields as text to preserve IDs, timestamps and multiline
   content. Edit only `grade`, `annotator`, `reviewer` and `notes`. Keep an
   unchanged copy of each first pass. Use `Ali-final.csv` in the training
   run and `$run/final/Baraa.csv` in the final evaluation run for adjudication.
3. Baraa reviews Ali's training labels and Basel reviews Baraa's final labels.
   Ali reviews Basel's uncertain temporal annotations separately. For every
   flagged or disputed row, the reviewer reads the original evidence and
   records an independent proposed grade before discussing the primary
   grade. As a lightweight check, review approximately 10% of the remaining
   pairs across queries and grade levels. Record the selected pair IDs, review
   coverage and disagreements. Expand review of similar cases if systematic
   differences emerge. Agree on a final integer for each disputed pair,
   or ask the third teammate to adjudicate. Keep unresolved rows blank until
   resolved. Preserve the first pass and both proposals.
4. Record both names and use this format in `notes` for disputed rows.
   `Issue=… | original grade=… | evidence=… | reviewer grade=… | feedback=… | agreed grade=… | reason=…`.
   Use “undecided” for an initially blank grade. Put only the agreed grade
   in `grade`. The run, query and article IDs identify the decision.
5. The primary owner and reviewer confirm complete human grades and resolved
   disputes. Score the single adjudicated file for each dataset. Ali
   coordinates metric comparison and the three failed-query analyses with
   Baraa and Basel. Never include a first pass or the master template
   alongside the final file. The scorers check fingerprints, pair coverage,
   duplicate pairs and grades. Review coverage and authenticity remain human
   responsibilities. Report the single primary annotator per dataset and
   the actual partial-review coverage as methodological limitations.

```powershell
python -m evaluation.retrieval_eval score --run-dir $run --judgments "$run/final/Baraa.csv"
```

Use [the report outline](report-outline.md) only after `$run/report.json`
exists. The same adjudicated grade applies to all four variants. Grades
1 and 2 count as relevant for Precision@10 and MAP@100. nDCG@10 keeps
all three grades. See [the scoring implementation](../retrieval_metrics.py).
