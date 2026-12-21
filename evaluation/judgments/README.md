# SCRUMIR-24 · Training and held-out retrieval judgments

All three teammates should use the shared rubric below. Baraa coordinated
the approved AI-assisted T1–T4 training evaluation; Ali judges Q1–Q15
after the freeze and Basel reviews the held-out queries and annotates the
temporal articles. Keep training and final evaluation separate. Never
tune on evaluation labels.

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

## Training first (Baraa)

Use the existing training run under
`data/processed/retrieval_training/scrumir25audit/` with its 210 distinct
T1–T4 pairs. Verify its recorded index and gazetteer provenance before use.
`judgments.csv` is the complete blank master. Baraa's full assignment
`Baraa-all.csv` contains the same rows. The previous `Ali-all.csv` and
three 70-row files are preserved as historical assignments. If transferring
the run to another computer, copy the full blank master to a new
`Baraa-all.csv` only if that destination is absent.

### Grade in the offline browser tool

Open [relevance_annotator.html](relevance_annotator.html) in Chrome or Edge
with `relevance_annotator.js` and `relevance_annotator.css` in the same
directory. Load `Baraa-all.csv` from the existing training run. The tool
verifies the exact 210 pairs and immutable source fields with SHA-256.
It displays one complete article and query at a time.

- Choose grades explicitly with the buttons or keys 0, 1, 2. Use the
  arrow keys or Previous/Next to navigate. F toggles the uncertainty flag.
  The ungraded and flagged filters retain original pair order.
- Browser storage saves each edit and restores the session on refresh.
  Because local storage can be cleared or unavailable, export
  `Baraa-draft.csv` frequently and keep dated backup copies outside the run.
  Importing a draft restores its grades and flags; conflicting browser work
  is kept and reported for manual reconciliation. Loading the blank master
  again cannot erase saved work.
- Flags are represented in the existing notes column by an explicit
  `[UNCERTAIN - REVIEW REQUESTED]` marker. This keeps draft and final CSVs
  compatible with the existing importer.
- For independent review, Ali opens the same page in his own browser,
  selects **Ali's review mode**, imports Baraa's draft and uses the flagged
  filter plus a representative sample of other pairs. He types his name,
  proposed grade and evidence without editing primary judgments. The
  separate **Export review sheet** button saves original judgments, flags
  and reviewer proposals in `Baraa-review.csv`. Keep that review sheet as
  evidence. Resolve disagreements together before updating the adjudicated
  grades, reviewer and notes in Baraa's session.
- When all 210 grades are present, export `Baraa-final.csv`. Preserve the
  first-pass draft separately and complete independent review before scoring.
  Save the adjudicated file in the training run directory. The browser tool
  never writes to the original CSV or marks a judgment independently reviewed
  on entry.

If a genuinely new training run is required, use a fresh run name with
`python -m evaluation.training_tuning prepare --run <new_run>`. It exports the
full blank master and Baraa's full assignment. Do not regenerate the existing
run simply to change ownership.

The professor explicitly approved AI-assisted relevance evaluation, as
reported by Baraa. The original `scrumir25audit/Baraa-final.csv` (146
AI-only grades, 64 summary-based decisions, 166 grade-0 and 44 grade-1
judgments) is preserved. Baraa submitted 15 individual decisions based
on Arabic summaries after the full-article AI audit and approved 12
additional AI proposals as a batch on 21 December. The current
`scrumir25reassessment/Baraa-final.csv` contains 144 grade-0, 62 grade-1
and four grade-2 labels: 53 current summary-based decisions and 157
AI-origin judgments. The latter include the 12 batch-approved proposals,
without independent human review. Full-English-article human verification
remains pending. Per-row provenance and the original evidence are retained.

The following command was used to score the approved mixed dataset; the
explicit methodology flag binds the record to the exact combined CSV.
Existing score reports are protected; do not rerun over them.

```powershell
$training = "data/processed/retrieval_training/scrumir25reassessment"
python -m evaluation.training_tuning score --run scrumir25reassessment --judgments "$training/Baraa-final.csv" --ai-assisted-methodology "$training/Baraa-training-methodology.json"
```

The command validated the existing frozen run and complete grade set and
saved `scores.json` and `proposed_tuning_record.json`. D19 achieved a
unique maximum mean training nDCG@10 of 0.610925, against D27's 0.582034
and D01's 0.532965 on the revised labels. The selected weights
(0.30, 0.30, 0.20, 0.20) and scales (7 days, 500 km) are frozen in
`src/retrieval/ranking.py` and `evaluation/tuning_record.json`.
The previous frozen record and original score report are preserved.
For a separate fully human-reviewed training experiment, the original
`--human-reviewed` option remains available. Basel reviews the existing 15 evaluation tuples,
including the mandatory Q1–Q5, before pooling. Use the fixed tuples without
performance-based changes.

## Prepare final evaluation once, after the freeze (Ali)

Baraa completed the revised training-only tuning and parameter freezing.
Ali uses the 509-pair D19 frozen run at `data/processed/retrieval_eval/run02`,
generated with the current `evaluation/tuning_record.json`. The earlier
507-pair D27 run (`run01`) is preserved as historical evidence.
For reproducibility, the commands below record how the final pool and
blank assignment were generated. The existing run is ready for judgment;
choose an unused directory for any genuinely new run.

```powershell
$run = "data/processed/retrieval_eval/run02"
python -m evaluation.retrieval_eval pool --run-dir $run --tuning-record evaluation/tuning_record.json
python -m evaluation.distribute_judgments --run-dir $run
```

The distributor reads the original blank `judgments.csv` and verifies it
against the frozen rankings, pool, current query sets, tuning record and
raw article fields. It cannot certify the human origin of training evidence.
It rejects previews, altered or prefilled rows and existing assignment
directories. All pairs go to `assignments/Ali.csv`; the actual size comes
from this frozen run. The previous 441-pair preview had no judgment template
and is excluded from final scoring. Outputs stay in the ignored run directory.

## Review and adjudicate

1. Ali receives the full Q1–Q15 assignment after training parameters are
   frozen. Keep rankings, pool
   provenance and scores hidden during the first pass. One article may
   require different grades for different queries.
2. Import UTF-8 CSV fields as text to preserve IDs, timestamps and multiline
   content. Edit only `grade`, `annotator`, `reviewer` and `notes`. Keep an
   unchanged copy of each first pass. Use `Baraa-final.csv` in the training
   run and `$run/final/Ali.csv` in the final evaluation run for adjudication.
3. Baraa reviews Ali's final labels. Independent review of Baraa's
   training labels remains a reported limitation of the approved experiment.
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
python -m evaluation.retrieval_eval score --run-dir $run --judgments "$run/final/Ali.csv"
```

Use [the report outline](report-outline.md) only after `$run/report.json`
exists. The same adjudicated grade applies to all four variants. Grades
1 and 2 count as relevant for Precision@10 and MAP@100. nDCG@10 keeps
all three grades. See [the scoring implementation](../retrieval_metrics.py).
