# SCRUMIR-24 · Judging the held-out retrieval pool

**Preparation only.** Before judging Q1–Q15, all three judges should discuss
the fictional examples below and agree on how to apply the shared rubric.
Keep the 210 T1–T4 training pairs separate. Never tune on evaluation labels.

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

## Prepare once, after the freeze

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
directories. Round-robin allocation keeps total loads and each query's
loads within one row of each other. Outputs stay in the ignored run directory.

## Review and adjudicate

1. Ali distributes only each person's `assignments/<name>.csv` and this guide.
   Keep rankings, pool provenance, scores and other judges' grades hidden
   during the first pass. One article may require different grades for different queries.
2. Import UTF-8 CSV fields as text to preserve IDs, timestamps and multiline
   content. Edit only `grade`, `annotator`, `reviewer` and `notes`. Keep an
   unchanged copy of each returned first pass. Work on copies under
   `$run/final/` with the same filenames.
3. Baraa reviews Ali, Basel reviews Baraa, and Ali reviews Basel. For every
   flagged or disputed row the reviewer reads the original evidence and
   proposes a grade. Discuss the difference and agree on one final integer.
   Preserve the original grade even if the decision changes. Keep unresolved
   rows blank and revisit them before scoring.
4. Record both names and use this format in `notes` for disputed rows.
   `Issue=… | original grade=… | evidence=… | reviewer grade=… | feedback=… | agreed grade=… | reason=…`.
   Use “undecided” for an initially blank grade. Put only the agreed grade
   in `grade`. The run, query and article IDs identify the decision.
5. Ali checks that all rows are reviewed and runs the scorer once on the
   three disjoint final files. Never include a first pass or the master
   template alongside them. The scorer checks fingerprints, pair coverage,
   duplicate pairs and grades. Human review remains the team's responsibility.

```powershell
python -m evaluation.retrieval_eval score --run-dir $run --judgments "$run/final/Ali.csv" "$run/final/Baraa.csv" "$run/final/Basel.csv"
```

Use [the report outline](report-outline.md) only after `$run/report.json`
exists. The same adjudicated grade applies to all four variants. Grades
1 and 2 count as relevant for Precision@10 and MAP@100. nDCG@10 keeps
all three grades. See [the scoring implementation](../retrieval_metrics.py).
