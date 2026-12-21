# SCRUMIR-25 integration verification

**Original audit status: PARTIAL.** Full corpus rebuild, the four real HTTP services and the automated test suite passed. Interactive browser verification, reciprocal human reviews and the team walkthrough were still open at that time. Final evaluation and delivery depend on human judgments and completion of the report and slides. See the [20 December browser verification](#interactive-browser-verification--20-december-2026) for the subsequent interactive checks.

The 15 evaluation tuples and their judgments are held apart from training. The Q1–Q5 examples in this report are integration demonstrations using the current experimental defaults. The report and the [team walkthrough](team-walkthrough.md) are evidence for [SCRUMIR-25](https://baraamasri99.atlassian.net/browse/SCRUMIR-25).

## Repository and environment

- The existing integration branch `SCRUMIR-25-run-end-to-end-integration-and-cross-review` was fast-forwarded to `origin/main` at `4e7e12118647a4a13c9356cc97fc36ab7a6b120d` before testing. This includes the merged retrieval evaluation harness (PR #19), frontend (#20) and temporal annotation page (#21), as well as the earlier system tasks. After the rebuild, PRs #22 (training tuning workflow) and #23 (judgment distribution workflow) merged; the branch was fast-forwarded again to `17a3964e2221314a9207d5addcbc84c5f25c870a`. Those PRs add evaluation code, tests and documentation without changing the indexing or ranking implementation.
- A fresh Python 3.11.15 virtual environment was created with `uv venv`. `uv pip sync --offline --python <fresh-python> requirements.txt` installed the pinned stack from the existing package cache. `uv pip freeze` listed all 74 pinned packages and `uv pip check --python <fresh-python>` reported all compatible. Imports of PyTorch, Transformers, Sentence Transformers, spaCy, Elasticsearch and FastAPI succeeded. The upstream downloads were already cached.
- Docker Compose v5.8.1 accepted `docker compose config --quiet`. The local container using `docker.elastic.co/elasticsearch/elasticsearch:8.19.26` was healthy. Elasticsearch reported version 8.19.26 and a green one-node `docker-cluster`; the Reuters index was initially absent.
- The `.env` configuration uses the project's local Elasticsearch URL. Indexer preflight checked the corpus, the gazetteer checksum and actual models. spaCy `en_core_web_lg` 3.8.0 and MiniLM revision `1110a243fdf4706b3f48f1d95db1a4f5529b4d41` were available locally.
- The locally available GeoNames snapshot is 2026-12-17, 220,791 retained rows, SHA256 `53efb73286d246b480fadfa6b5af868ccbcc0038e8ae2b22f1750c5b834a1e87`. Prior SCRUMIR-14 evidence used a 2026-12-16 extract with 220,783 rows. Agree on and distribute a single checksum-verified snapshot before the final evaluation so extraction and map counts are comparable.

### Safe rebuild

Follow the [README setup and index rebuild](../README.md#rebuild-the-reuters-index-scrumir-14). The documented `--rebuild` command replaces the project's existing Reuters index. During this audit, the index was absent, so the actual `build_index(RAW_DIR, INDEX)` function was called with an accidental-deletion guard on the Elasticsearch indices client's `delete` method. The parser, NLP models, mapping creation, bulk requests and count verification operate against the real Elasticsearch container. Existing Docker volumes and raw SGML were preserved. For a later full rebuild, use a separate environment if the populated index needs to be kept.

| Rebuild measurement | Observed |
| --- | ---: |
| SGML files and parsed unique IDs | 22 / 21,578 |
| NORM / BRIEF / UNPROC | 19,043 / 1,798 / 737 |
| Missing title / content / dateline | 737 / 1,799 / 2,536 |
| Missing date / ID | 0 / 0 |
| Bulk batches | 21 × 1,000 + 578 |
| Indexed / failed | 21,578 / 0 |
| Refreshed Elasticsearch count | 21,578 |
| Geopoint dateline / body / PLACES fallback / missing | 18,729 / 435 / 484 / 1,930 |
| Embeddings present / absent | 21,577 / 1 |
| Truncated input count | 3,933 |
| Rebuild time including preflight | 2,557.65 s (42 min 38 s) |

An independent scan matched every Elasticsearch `_id` to its stored string `id` and the complete set to `parse_reuters`. All three nested mappings and the 384-dimensional vector mapping were present. Sample vectors on IDs 1, 10001 and 21578 had 384 finite values and nonzero norms; article 12793 had empty title and body and no vector. Article 1 contained the handout week range 1987-02-16 to 1987-02-22. The live `_analyze` request against `content_analyzer` for `Showers continued throughout the week in <b>Bahia</b>` returned `[shower, continu, throughout, week, bahia]` as required. The prior indexer evidence and this rebuild agree on the corpus, vector and geopoint counts. The raw summary and empty item-failure log are under `data/processed/indexing/` locally.

## Complete Python test suite

With the full index populated and the fresh Python environment active, the following command ran on Windows:

```powershell
$env:HF_HUB_OFFLINE = '1'
$env:OMP_NUM_THREADS = '4'
$env:OPENBLAS_NUM_THREADS = '1'
$env:IR_TEST_REAL_EMBEDDINGS = '1'
$env:IR_TEST_REAL_RETRIEVAL = '1'
$env:IR_TEST_REAL_API = '1'
$env:IR_TEST_REAL_EVAL = '1'
python -m unittest discover -s tests -v
```

The first run, before PRs #22 and #23, had **208 passed, zero failures, zero skipped (52.025 seconds)**. The suite combines isolated unit/mocked-service tests, actual Reuters parsing, actual spaCy and GeoNames, real MiniLM inference, real disposable-index mapping/rebuild/retrieval/analytics checks, and the live full-corpus API and evaluation retrieval checks. The disposable indexer test verifies a rebuild twice and checks a separate control index; the complete corpus was rebuilt once. The prior map and timeline fixtures passed using this snapshot, including the independent geographic-filter and distinct-parent checks. The test suite verifies grading formulas using controlled labels. No final human retrieval metrics have been calculated.

After incorporating PRs #22 and #23, the same command passed **220 tests with zero failures and zero skips in 46.753 seconds**. The twelve added tests cover training grid configuration, candidate reuse and restoration of ranking constants, training/evaluation isolation, synthetic metric and judgment validation, and judgment distribution integrity.

The real preview command `python -m evaluation.retrieval_eval pool --run-dir data/processed/retrieval_eval/scrumir25preview` successfully retrieved all 15 evaluation queries for four variants and saved 441 deduplicated query/article pairs from the top-20 pools. This preview has no judgment CSV and is excluded from training and final metrics. After training is frozen, regenerate in a new run directory with the genuine tuning record.

The real `python -m evaluation.training_tuning prepare --run scrumir25audit` command also succeeded. It generated a separate, blinded training pool of **210** query/article pairs (T1: 61, T2: 68, T3: 61, T4: 20) and three assignment CSVs in `data/processed/retrieval_training/scrumir25audit/`. All three contain exactly 70 rows with zero filled grades. The team can use this run if they adopt its exact index and gazetteer provenance. No human grades or selected parameters have been created. The judgment distributor and scorer require genuine frozen training evidence before the evaluation assignments can be generated.

### Manual evaluation readiness recheck (20 December 2026)

At the time of this recheck, the assignment was `Ali-all.csv`, containing all 210 original training pairs in the run above. The three 70-row files document the earlier distribution. All grades remained blank. The full assignment and master matched the frozen pool and the original Reuters article text.

The recheck used index `reuters21578` (UUID `fqdv0gNSTiucZPGgcWlR2Q`, 21,578 documents, Elasticsearch 8.19.26), the same 17 December GeoNames snapshot and the same pinned MiniLM revision. A read-only replay against the current browser-fix revision `ab1b713` reproduced the exact top 20 (IDs, order and scores) of all 156 saved training rankings, including the 36 D configurations for each training tuple. A few low-ranked T1 candidates differed, with no change to the deduplicated 210-pair pool. The old and current MiniLM outputs for the training queries were identical. The saved run records a dirty worktree at `17a3964` and Python 3.11.15; the recheck ran on Python 3.11.9. Preserve this provenance when reporting the training experiment.

The existing geographic predictions and both metric tables were verified against the seed-42 sample. The saved results designate text plus dateline as primary. For the course report, review the handout's text-georeference definition and use the already measured text-only result as the main comparison, with the dateline-inclusive result explicitly identified as supplemental. The historical results are retained.

Basel's offline annotation page contains the original 50 seed-43 articles and separate handout article, with zero reviewed at the time of this check. The 441-pair preview is still experimental. Final tuning, pooling and scores await genuine human judgments. Follow the [manual workflow](../evaluation/judgments/README.md).

After the agreed ownership swap, Baraa receives the same blank 210-pair training assignment in `Baraa-all.csv`; Ali reviews his uncertain training cases and a representative sample. Ali will receive the complete final Q1–Q15 assignment in `assignments/Ali.csv` after Baraa coordinates training-only tuning and parameter freezing. Baraa reviews Ali's final judgments. The earlier CSVs and all frozen evidence are preserved.

### AI-assisted training selection and final assignment (20 December 2026)

Baraa reported explicit professor approval of AI-assisted relevance evaluation. The combined T1–T4 training file `scrumir25audit/Baraa-final.csv` preserves 146 AI-only proposals and 64 Baraa decisions based on Arabic summaries, including 35 changes. It contains 166 irrelevant and 44 partly relevant labels, with zero fully relevant labels. Human full-article verification and independent review remain pending; these are limitations of this training-only experiment. The original pool, proposals, human decisions and per-row provenance are retained.

All 36 configurations were measured against the original frozen rankings. D27 uniquely maximized mean training nDCG@10 at 0.600149 compared with initial D01's 0.404931. The selected weights are 0.30 BM25, 0.30 semantic, 0.20 temporal and 0.20 spatial, with 14-day and 1,000-km scales. All grid scores and source hashes are saved in `scrumir25audit/scores.json` and `evaluation/tuning_record.json`. The new frozen evaluation run `data/processed/retrieval_eval/run01` contains 507 distinct pairs; Ali's blank assignment is `assignments/Ali.csv`. The 441-pair experimental preview is retained. Final relevance judgments and effectiveness metrics are pending.

### Training reassessment and refreeze (21 December 2026)

Baraa submitted 15 individual decisions after reading Arabic full-article-based summaries, and approved 12 additional AI-generated proposals as a batch. The revised training dataset has 144 grade-0, 62 grade-1 and 4 grade-2 judgments. Current label origins are 53 summary-based human decisions and 157 AI-origin proposals. Independent human review and full-English-article human verification remain pending. The exact original T1–T4 pool and rankings were copied to `data/processed/retrieval_training/scrumir25reassessment/`; the previous D27 record and all earlier judgments and scores were preserved.

The official scorer measured all 36 configurations using the revised training labels. D19 (0.30/0.30/0.20/0.20, 7 days, 500 km) uniquely maximized mean nDCG@10 at 0.610925. D27 scored 0.582034 and D01 scored 0.532965 on those same labels. The grid scores were independently reproduced by repeating the scorer's measurement function against the saved rankings and validated judgments. The selected constants and active tuning record match. Elasticsearch 8.19.26 still contains the original index UUID `fqdv0gNSTiucZPGgcWlR2Q` and 21,578 articles.

After the refreeze, the real evaluation harness retrieved all Q1–Q15 and A–D rankings and generated 509 distinct pairs in `data/processed/retrieval_eval/run02`. Ali's current blank assignment is `run02/assignments/Ali.csv`. The previous 507-pair D27 run and the 441-pair experimental preview remain preserved. No final labels or metrics were generated. The complete Python suite with all real-inference, retrieval, API and evaluation flags enabled passed 227 tests in 66.611 seconds, with zero failures or skips.

## Real HTTP search and analytics

An independent audit started Uvicorn on an available loopback port and used actual HTTP requests to the four service routes. This supplements the FastAPI TestClient tests in the suite. The raw responses, analyzer results and repeat-check measurements are saved locally in `data/processed/integration/http-audit.json` (ignored by Git). All four services answered as contracted. Successful requests returned warnings arrays; the unresolved-only searches and filtered analytics returned HTTP 422, while a request with text and two unresolved components returned HTTP 200 and both warnings. A temporarily configured unreachable loopback Elasticsearch endpoint produced HTTP 503 and `{error, warnings}` on each route, without shutting down Elasticsearch or changing `.env`. The frontend page, JavaScript, CSS and map assets were served with HTTP 200. A browser session was unavailable, so interactive rendering with the real API still needs teammate verification.

To repeat the service checks, start the documented API (`python -m uvicorn src.api.main:app --host 127.0.0.1 --port 8000`) while the built index is available and use a second PowerShell terminal:

```powershell
$api = 'http://127.0.0.1:8000'
foreach ($prefix in 'co','coc','cocao','opec oil') {
    Invoke-RestMethod "$api/autocomplete?q=$([uri]::EscapeDataString($prefix))"
}
$queries = Get-Content evaluation/queries.json -Raw | ConvertFrom-Json
foreach ($q in ($queries | Select-Object -First 5)) {
    $tuple = @{text=$q.text; time=$q.time; place=$q.place}
    foreach ($variant in 'A','B','C','D') {
        $body = $tuple + @{variant=$variant;limit=10}
        $result = Invoke-RestMethod "$api/search" -Method Post -ContentType 'application/json' -Body ($body | ConvertTo-Json)
        "$($q.id) $variant — $($result.total) candidates"
        $result.results | Select-Object id,title,date,score
        $result.warnings
    }
    foreach ($route in 'georeferences','timeline') {
        Invoke-RestMethod "$api/$route" -Method Post -ContentType 'application/json' -Body ($tuple | ConvertTo-Json)
    }
}
Invoke-RestMethod "$api/timeline" -Method Post -ContentType 'application/json' -Body '{}'
```

### Query normalization

All five original tuples normalized without warnings. Text, time and place strings were retained; absent components remained empty.

| Query | Text | Time input | Place input | Inclusive time range | Resolved `(lat, lon)` |
| --- | --- | --- | --- | --- | --- |
| Q1 | cocoa harvest | February 1987 | Brazil | 1987-02-01 – 1987-02-28 | (-10, -55) |
| Q2 | oil prices OPEC | last week of March 1987 | Persian Gulf | 1987-03-25 – 1987-03-31 | (27, 51) |
| Q3 | interest rates | — | Tokyo | null | (35.6895, 139.69171) |
| Q4 | grain exports | April 1987 | — | 1987-04-01 – 1987-04-30 | null |
| Q5 | — | 15 June 1987 | London | 1987-06-15 – 1987-06-15 | (51.50853, -0.12574) |

### Actual top-10 rankings

Each row contains the candidate union size, its ordered top ten Reuters IDs and the first result's title and score from the final HTTP audit. The top-ten ranks and scores were identical on two consecutive requests for every query/variant pair. All observed unions fit the 500-per-active-stream limit. The tests also verify stream isolation, lexical title boosting, union and complete-candidate rescoring, normalization, Gaussian decay, missing components and document fields, and numeric-ID/date ties. Q5 A/B returned HTTP 200 with no ranked results and a warning explaining that text was unavailable. Both C/D had 984 candidates and identical ranks for Q5.

| Query | Variant | Candidates | First title (score) | Top-10 IDs in rank order |
| --- | --- | ---: | --- | --- |
| Q1 | A | 246 | BRAZIL GRAIN HARVEST FACES STORAGE PROBLEMS (1.0000) | 15106, 1785, 1582, 21530, 18531, 18375, 14440, 9919, 8613, 1 |
| Q1 | B | 586 | TORRENTIAL RAINS HALT ARGENTINE GRAIN HARVEST (0.8658) | 1582, 1, 15106, 1785, 9919, 8613, 11811, 14440, 18375, 21530 |
| Q1 | C | 1,216 | TORRENTIAL RAINS HALT ARGENTINE GRAIN HARVEST (0.7534) | 1582, 1785, 1, 275, 15106, 9919, 8613, 14440, 21530, 18531 |
| Q1 | D | 1,499 | BAHIA COCOA REVIEW (0.7548) | 1, 1582, 1785, 275, 15106, 9919, 8613, 3225, 11811, 14440 |
| Q2 | A | 500 | INTERNATIONAL SPOT OIL PRICES FIRM ON OPEC ACCORD (1.0000) | 19588, 19285, 17359, 6208, 6177, 3571, 1909, 19560, 17478, 4714 |
| Q2 | B | 779 | U.S. OIL PRICES STRONG AHEAD OF OPEC MEETING (0.9236) | 19285, 19588, 6208, 6177, 17359, 3571, 1909, 144, 597, 19560 |
| Q2 | C | 1,431 | OPEC WANTS 18 DLR OIL PRICE - OAPEC OFFICIAL (0.6507) | 6208, 6177, 8672, 8610, 11723, 5167, 19588, 19285, 10228, 9031 |
| Q2 | D | 1,684 | OPEC WANTS 18 DLR OIL PRICE - OAPEC OFFICIAL (0.6965) | 6208, 6177, 8672, 8610, 19285, 5167, 11723, 19588, 10228, 6348 |
| Q3 | A | 500 | UAE TO RECOGNISE CONTRACTUAL INTEREST RATES (1.0000) | 17247, 17063, 3493, 322, 20769, 15552, 15310, 14642, 12073, 6350 |
| Q3 | B | 822 | JAPAN TO PROMOTE INTEREST RATE LIBERALISATION (0.9096) | 322, 3493, 17063, 17247, 6350, 12073, 20769, 1995, 15310, 13024 |
| Q3 | C | 991 | JAPAN TO PROMOTE INTEREST RATE LIBERALISATION (1.0000) | 322, 7538, 17247, 17063, 3493, 20769, 15552, 15310, 14642, 12073 |
| Q3 | D | 1,295 | JAPAN TO PROMOTE INTEREST RATE LIBERALISATION (0.9255) | 322, 7538, 3493, 17063, 17247, 6350, 12073, 20769, 1995, 15310 |
| Q4 | A | 500 | EXPORT BUSINESS - GRAINS/OILSEEDS COMPLEX (1.0000) | 14716, 13179, 4637, 13861, 13173, 12428, 12361, 11316, 11065, 7215 |
| Q4 | B | 721 | EXPORT BUSINESS - GRAINS/OILSEEDS COMPLEX (0.9155) | 14716, 13179, 4637, 12428, 11065, 11316, 7215, 13861, 13173, 12361 |
| Q4 | C | 981 | EXPORT BUSINESS - GRAINS/OILSEEDS COMPLEX (1.0000) | 14716, 13179, 13861, 13173, 12428, 12361, 11316, 11065, 15500, 4637 |
| Q4 | D | 1,194 | EXPORT BUSINESS - GRAINS/OILSEEDS COMPLEX (0.9304) | 14716, 13179, 12428, 11065, 11316, 13861, 13173, 12361, 15500, 15890 |
| Q5 | A | 0 | — | — |
| Q5 | B | 0 | — | — |
| Q5 | C | 984 | ISO DEFERS DEBATE ON BUDGET CONTRIBUTIONS (1.0000) | 18396, 18395, 18446, 18438, 18435, 18961, 18924, 18899, 18867, 18774 |
| Q5 | D | 984 | ISO DEFERS DEBATE ON BUDGET CONTRIBUTIONS (1.0000) | 18396, 18395, 18446, 18438, 18435, 18961, 18924, 18899, 18867, 18774 |

**Ranking change.** In Q1, article 1 (BAHIA COCOA REVIEW, 26 February, Salvador coordinates -12.97563/-38.49096) moves from A rank 10 to C rank 3 and D rank 1. Its publication date lies inside the query month. Article 15106, A rank 1, was published on 8 April, 39 days after the February range, so its temporal Gaussian is much smaller; it falls to rank 5 in C. Semantic scoring also helps article 1 rise in D. The query represents Brazil using a single country point, so spatial distance is an approximation even for an article located in Brazil. These are observations from the interim parameters (0.40/0.30/0.15/0.15, 7 days, 500 km). Human judgments and a frozen tuning record are needed to compare effectiveness.

**Candidate stability limitation.** The initial strict repeat check exposed Q2-B returning 779 then 778 union candidates. Repeating identical MiniLM text yielded bit-identical 384-dimensional vectors. Direct Elasticsearch kNN calls with a fixed vector each returned 500 candidates, but the first and second calls exchanged IDs 21380 and 11109 near the cutoff; additional calls stabilized. The final audit again observed 779/778 for Q2-B, while its top ten IDs and scores were exactly equal. All other candidate totals repeated exactly. The reranker deterministically sorts the selected candidate set, but the approximate kNN backend can change a candidate near the cutoff. Preserve the actual saved ranks and pool of each evaluation run; do not assume an independent rerun reproduces every candidate. The approved candidate limits and scoring policy remain in use.

### Autocomplete, map and timeline

- `co` returned zero suggestions; `coc` and `cocao` each returned ten distinct titles including BAHIA COCOA REVIEW; `opec oil` returned nine distinct OPEC/oil titles. The expected typo fallback and three-character minimum worked.
- An independent scan counted each extracted surface name once per parent article and each original Reuters label once per document. The top-ten extracted names matched the API exactly. The leading extracted surface name `U.S.` appeared in 3,309 articles, whereas Reuters `usa` appeared in 12,541. Other examples were extracted `Japan` (1,154) versus Reuters `japan` (1,136); extracted `Brazil` (419) versus Reuters `brazil` (332). These count different representations of geographic information.
- The unfiltered daily histogram matched independent publication-day counts for all 237 days, including zero-count days, summing to 21,578. Q1–Q5 filtered analytics matched 1, 6, 143, 571 and 2 parent articles respectively. The count for each query agreed with Elasticsearch's separate parent count. The map returned at most ten places; distinct counts, nested same-mention identity matching, country matching, time filtering and no arbitrary radius were exercised by the real analytics tests.

## Integration fix

The frontend kept a request counter to ignore obsolete search responses, but Clear and submitting an empty query did not invalidate a pending response. A delayed response could restore both the old article list and the old map markers after the query was cleared. `frontend/app.js` now invalidates pending search responses before each submit and when Clear is clicked. The new `tests/test_frontend_requests.js` executes the page's JavaScript with a minimal DOM fixture and delayed response. Both cases failed before the fix and passed afterward.

```powershell
node --test tests/test_frontend_requests.js
node --check frontend/app.js
python -m unittest -v tests.test_frontend
```

Observed results: three JavaScript tests passed (two regression cases and a current-response control), JavaScript syntax check passed, and all four Python frontend tests passed. The JavaScript regression test uses the built-in Node test runner and does not affect the dependencies needed to run the frontend.

## Open delivery requirements

- The training tuples and harness are implemented. Final weights and scales still require genuine training relevance labels, measured training-only tuning and a frozen tuning record. SCRUMIR-24 needs completed pooled judgments, variant metrics and three failed-query analyses. Experimental Q1–Q5 outputs are useful for contract verification only.
- SCRUMIR-22 contains the previously recorded evaluation of 500 sampled country-extraction predictions. The temporal sheet has 50 randomly sampled articles plus article 1 as a separate handout check. All 51 entries have `reviewed: false` at the time of this audit. Human annotation and review are required before temporal metrics are reported.
- [Reciprocal human code review and team walkthrough](team-walkthrough.md) remain to be performed by Baraa, Ali and Basel. Each teammate must explain the entire pipeline and witness or perform a clean rebuild. The review checklist identifies the required checks and concrete review topics by owner.
- The final report (SCRUMIR-26), slides and demonstration (SCRUMIR-27) must use the genuine evaluation and integration evidence.

## SCRUMIR-25 acceptance checklist

| Criterion | Status | Evidence |
| --- | --- | --- |
| Reproducible clean setup and full rebuild | Pass, local cached assets | Fresh pinned environment and real 21,578-document rebuild; independent ID and mapping checks. |
| Four API services and all required examples | Pass | Real HTTP requests, Q1–Q5 × A–D, autocomplete examples, 422/503 and warnings. |
| Variant-specific ranking, empty Q5, tie handling | Pass with documented kNN limitation | All top-ten repeats identical; full suite stream-isolation and scoring tests. |
| Analytics distinct parents, Reuters comparison, filtering and timeline | Pass | Independent scan, full 237-day histogram, filtered counts, actual nested aggregation tests. |
| Frontend startup and real service compatibility | Partial | Real HTTP assets, static/frontend tests and delayed-response regression passed; interactive browser check open. |
| Evaluation integration | Partial | Real 15-query preview and separate training pool generated; genuine human labels, tuning freeze and final effectiveness metrics remain pending. |
| Reciprocal review and team walkthrough | Pending human participation | [Review and walkthrough checklist](team-walkthrough.md). |
| Integration fixes documented and tested | Pass | Stale frontend search-response fix, two reproduced failures, three passing JS tests, latest 220-test Python suite. |

## Interactive browser verification — 20 December 2026

**Interactive browser verification: COMPLETED after fixes.** This is a new
verification of the live application. The preceding results and checklist
record the original audit. Human evaluation, training-only tuning and parameter
freezing, reciprocal review, team walkthrough, report and slides remain open.

### Environment and protection of project evidence

- Local branch `SCRUMIR-25-demo-browser-verification` was created from
  `origin/main` at `e36d3cead82e3fbd2f6bea20c8c7cfc1cedba8ed`.
- Windows 11, the project Python 3.11.9 virtual environment, Docker
  Elasticsearch 8.19.26, existing GeoNames and pinned MiniLM caches.
  The launcher was run with `-NoBrowser` using the documented command.
  The corrected cold-start check used process-local `OMP_NUM_THREADS=4`
  and `OPENBLAS_NUM_THREADS=1`, as did the full integration tests.
- Browser: installed Google Chrome **158.0.8127.108**, controlled through
  Playwright Core **1.66.1** in an isolated headless browser session.
  Automation used real browser clicks, form fills, keyboard navigation,
  pointer hover, DOM inspection and actual network request/response assertions.
  The browser automation package was installed under the Windows temporary
  directory. Project dependencies were unchanged. Mock mode was inactive.
- The populated index remained healthy and had **21,578** articles before
  and after the work, with the same UUID `fqdv0gNSTiucZPGgcWlR2Q`.
  The launcher-owned FastAPI process was restarted for the backend fix.
  Docker and the indexed collection were preserved. SHA-256 comparisons
  verified 53 protected source, contract, ranking, mapping, dependency and
  evaluation artifact files were unchanged. No training or evaluation runs
  were regenerated and no human labels were created or edited.

### Reproduced defects and minimal fixes

| Reproduction in Chrome before the change | Root cause | Correction and real-browser retest |
| --- | --- | --- |
| On a cold backend, immediately click Q1 then Q2 with D. Q1 returned 200 but Q2 returned 503. Backend traceback reported PyTorch `Cannot copy out of meta tensor; no data!`. The launcher had reported ready after checking A. | Concurrent cache misses could initialize the same MiniLM model twice. A's lexical-only readiness check did not exercise MiniLM. | Serialize model acquisition with a lock in `src/extraction/embeddings.py`, retaining the cached model and all inference settings. `scripts/start.ps1` now warms and verifies D before announcing readiness. On the fresh backend, both rapid browser requests and the semantic readiness request succeeded, with Q2 shown last. |
| Load the whole collection, then submit the unresolved place `zzzznotarealplace`. Timeline returned 422 and removed the chart, yet the prior 237 table rows remained visible. | The failure branch cleared the in-memory chart buckets while leaving the old table. | Clear prior chart buckets, table, place markers/table and warnings as requests begin in `frontend/app.js`. The same invalid request showed warnings/errors with empty table and chart. A genuinely empty result returned 237 zero-count days. |
| Type `coc`, hold the real autocomplete response, press Escape and release it. Ten suggestions reopened. The dropdown could obscure controls. | Closing suggestions and changing text did not immediately invalidate requests and the debounce timer. | Closing/editing invalidates the suggestion counter and timer, and replies must match the current prefix and focus. Escape, a shorter prefix and a different prefix all rejected delayed older replies. Keyboard and mouse selection passed. |
| Hold an actual variant A response and select C before releasing it. The selected control showed C but the results reported A. | The variant change did not invalidate the pending search. | Variant changes clear stale search results and prompt the user to press Search. New searches also clear old rows and result markers while loading. Clear, empty submission, variant changes and out-of-order responses all retained the latest action. |
| Search time-only `1987 February` with explicit reference date 1987-12-31. Analytics counted 21,578 articles and the first ranked result was dated October 20. `February 1987` correctly counted 229. | The normalizer combined a bare year and a separately resolved month into one overly broad range. | Reorder an exact year-first month query before using the existing temporal rule engine. The actual browser then returned February dates and 229 articles for either word order. Document extraction was preserved. |
| A 320-pixel viewport overflowed to 366 pixels and timeline tick labels collided. | A forced 320-pixel chart minimum widened the grid even after stacking the panels. | Use measured chart width, responsive grid tracks and spaced timeline ticks. At 320 pixels the document width was 320 and chart width 258, with controls available and readable axis labels. The reference date control also now visibly identifies its search-only scope, preserving the analytics API's default anchor. |

### Browser evidence after corrections

All 20 handout query/variant interactions returned HTTP 200. Below,
each entry is the actual candidate union count / first ranked Reuters ID
in the final browser run. Each nonempty response rendered all ten requested
results with matching titles, dates, IDs, scores and representative points.
Q5-A/B displayed zero results and the required warning.

| Query | A | B | C | D | Filtered timeline total / places |
| --- | --- | --- | --- | --- | --- |
| Q1 | 246 / 15106 | 586 / 1582 | 1216 / 1582 | 1499 / 1 | 1 / 5 |
| Q2 | 500 / 19588 | 778 / 19285 | 1431 / 6208 | 1684 / 6208 | 6 / 10 |
| Q3 | 500 / 17247 | 822 / 322 | 991 / 322 | 1295 / 322 | 143 / 10 |
| Q4 | 500 / 14716 | 721 / 14716 | 981 / 14716 | 1194 / 14716 | 571 / 10 |
| Q5 | 0 / — | 0 / — | 984 / 18396 | 984 / 18396 | 2 / 7 |

| Interactive scenario | Result |
| --- | --- |
| Startup and whole collection | Pass. Real page, local assets and four routes. 10 top places, 237 daily buckets totaling 21,578. Initial readiness includes successful semantic inference. |
| Query types and limits | Pass. Text-only, time-only, place-only and combined requests, result limits 1, 3 and 100, and browser validation of invalid bounds 0 and 101. |
| Reference date | Pass. Explicit 1987-06-22 for “last week” produced ranked dates in June 15–21. Omitting the anchor used 1987-10-20. The default analytics anchor yielded zero matching articles for that relative period, and the interface identifies the reference date as search-only. Soft-ranked dates outside an empty requested period are legitimate nearest candidates. |
| Unresolved inputs and empty results | Pass. Only invalid place or impossible date returned 422 with warnings. Partial invalid inputs with valid text retained results and warnings. No-hit text produced zero results, places and daily counts. Empty form submission cleared search results and restored whole-collection analytics. |
| Autocomplete and navigation | Pass. `co` showed none, `coc` and `cocao` each showed 10 suggestions including BAHIA COCOA REVIEW, `opec oil` showed 9 suggestions. ArrowDown, ArrowUp, Enter, mouse selection, Escape, blur and delayed response scenarios were exercised. |
| Map and daily chart | Pass. Verified projected marker coordinates, place names and counts, all returned daily dates and counts against the actual API JSON, 237 chart bars, empty/failure states, hover tooltips on both map marker layers and histogram, and expandable daily table. Nearby markers can overlap at their centers, so a visible part of the marker was hovered. |
| Rapid interactions | Pass. Two rapid D searches during fresh model initialization succeeded. Actual responses delayed by the browser test harness were released after Clear, empty submission, variant selection and a newer query; earlier responses did not replace the latest valid view. |
| Network and server errors | Pass. A simulated browser transport timeout (`net::ERR_TIMED_OUT`) showed the API reachability error and no previous ranked rows. A separate FastAPI instance on port 8107 was configured with unavailable loopback Elasticsearch port 8108. All four actual routes returned 503 and showed errors without stale data. That isolated instance was shut down, leaving the normal application and Elasticsearch running. |
| Responsive layout and JS exceptions | Pass. Tested 1366×768, 1024×768, 390×844 and 320×720; document widths matched all viewports, form controls stayed within them and chart SVG widths fit the panels. Tested the dark theme as well. Zero unhandled page exceptions. Console resource errors were the intentional 422/transport failures and incidental missing favicon. |

### Automated checks

```powershell
node --check frontend/app.js
node --test tests/test_frontend_requests.js
python -m unittest -v tests.test_frontend tests.test_api
# Full suite with the actual cached models and Elasticsearch
$env:HF_HUB_OFFLINE = "1"
$env:OMP_NUM_THREADS = "4"
$env:OPENBLAS_NUM_THREADS = "1"
$env:IR_TEST_REAL_EMBEDDINGS = "1"
$env:IR_TEST_REAL_RETRIEVAL = "1"
$env:IR_TEST_REAL_API = "1"
$env:IR_TEST_REAL_EVAL = "1"
python -m unittest discover -s tests -v
```

JavaScript syntax passed and all **8** JavaScript regression tests passed.
The focused API/frontend suite ran 27 tests (25 passed, 2 opt-in live tests
skipped in that run). Both live tests ran in the full suite. The full Python
suite passed **223 tests in 117.627 seconds with zero skips and failures**,
including the added concurrent model-initialization and year-first month
tests, live model inference, real retrieval and API integration. PowerShell
syntax parsing and Git diff validation passed. The final Playwright matrix
and additional interaction assertions passed without page exceptions.

### Remaining demo considerations

The website is ready for the tested local demonstration scenarios. Allow
the launcher to complete its first semantic request before beginning the
demo, particularly if the machine is under memory pressure. The earlier
approximate kNN cutoff limitation still applies. The coordinate map can
contain overlapping markers, with the associated table remaining readable.
The timeout test deliberately simulated a browser transport failure without
disconnecting the real network. Final retrieval effectiveness metrics,
human temporal labels, cross-review and delivery work remain pending.
No ranking weights, relevance judgments, query sets, mapping or index
contents were changed by this verification.
