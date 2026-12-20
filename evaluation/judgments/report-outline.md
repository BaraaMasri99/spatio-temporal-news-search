# SCRUMIR-24 · Retrieval results and error analysis

**Unfilled report outline.** Populate only from the adjudicated evaluation
run. Empty cells are pending measurements. Keep training results separate.

## Evidence and protocol

Record `run_id`, `judgment_sha256`, `metadata` (index UUID, commit, model
environment), `parameters` (model revision, weights, scales, candidate and
ranking depths), and the training-only selection evidence in `tuning_record`.
Record `judged_pairs`, each query's `pool_sizes` and `relevant_in_pool`.
Summarize Ali's training-label count and Baraa's final-label count separately.
Record reviewer identities, actual review coverage, ambiguous cases,
disagreements and resolutions from the review notes. Cite the handout,
dataset, implementation, human contributions and AI use.

## Overall effectiveness

Copy the three metrics from `report.json → variants → A/B/C/D` using
`precision_at_10`, `map_at_100` and `ndcg_at_10`. Use `D_minus_A` for the
signed difference row. Compare values before rounding.

| Variant | Precision@10 | MAP@100 | nDCG@10 |
| --- | ---: | ---: | ---: |
| A · BM25 | | | |
| B · BM25 + semantic | | | |
| C · BM25 + time + place | | | |
| D · all four | | | |
| D − A | | | |

## Query-level comparison

Repeat the row below for every Q1–Q15 tuple. Each metric cell holds A/B/C/D
in that order. Use `variants[variant].per_query[qid]` and subtract A from D
for each metric. Per-query `ap_at_100` becomes MAP@100 when averaged over
all 15 queries. Report wins, ties and losses separately for each metric.

| ID and intent | P@10 | AP@100 | nDCG@10 | D − A for each metric | Evidence |
| --- | --- | --- | --- | --- | --- |
| | | | | | |

Check `retrieved`, `warnings` and `unjudged_at_100`. Explain text-free
queries where A/B have no permitted signal. Use `Q1_Q5_top_10` for the
required five top-ten comparisons. Trace one time/place ranking change
with IDs, ranks, grades and original article evidence. Distinguish a change
in candidate membership from a change in order among shared candidates.

## Three failed queries

Select three distinct cases only after examining measured performance.
Look for low absolute quality or a substantial regression. Explain the
selection criterion and check whether few relevant pooled documents or
missing judgments limit the interpretation.

| Case | Query and metric evidence | Missed or overranked IDs, ranks and grades | Supported cause and alternative explanation | Proposed follow-up |
| --- | --- | --- | --- | --- |
| 1 | | | | |
| 2 | | | | |
| 3 | | | | |

For each case, compare the requested components against actual article
text, dates, and locations. Consult `rankings.json`, `pool.json` and final
review notes. Check for lexical mismatch, semantic drift, temporal or
geographic mismatch and missing extracted information. Verify any claimed
extraction error with the indexed fields and source. Label hypotheses
explicitly. A missing top-100 hit alone cannot prove candidate exclusion.
Keep the evaluated parameters frozen.

## Limitations

Each query's pool is the deduplicated union of the top 20 from each variant.
Every pooled pair requires a human grade. Outside the pool, unjudged ranks
receive zero even if potentially useful. Report how this affects comparisons,
especially at depth 100. Disclose that each dataset has one primary relevance
annotator with independent review of a subset, which may leave residual
annotation bias. Precision@10 divides by ten. AP@100 divides by the
number of relevant articles in the judged pool. Both treat grades 1 and 2 as
relevant. nDCG@10 uses graded gain `2^grade - 1`, discount `log2(rank + 1)`
and the judged pool's ideal order. Empty lists, zero relevant denominators
and zero ideal DCG contribute zero as applicable.
