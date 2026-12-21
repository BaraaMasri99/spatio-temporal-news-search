# SCRUMIR-25 team walkthrough and reciprocal review

The shared contract is [AGENTS.md](../AGENTS.md). All three teammates should be able to trace an article from Reuters to the interface, explain a query from input to ranking and analytics, and reproduce the evaluation. Record the review date, reviewer, findings, corrective commit and retest result for each assigned module in the SCRUMIR-25 pull request. The checklists below are preparation for human review.

## 1. Trace a document through the system

| Owner | File and entry point | What to explain |
| --- | --- | --- |
| Ali (7) | `docker-compose.yml`, `requirements.txt`, `.env.example` | Python 3.11 and pinned Elasticsearch 8.19.26, a single local index, model and gazetteer setup. |
| Basel (8) | `src/parsing/reuters_parser.py`: `parse_reuters`, `parse_article`, `parse_date` | Tolerant latin-1 SGML parsing, NEWID as string, handling absent fields and BRIEF/UNPROC articles, no invented timezone or email. |
| Basel (9) | `src/extraction/temporal.py`: `extract_temporal`, `extract_article_temporal`, `normalize_query_time` | Publication date anchors document expressions; inclusive start/end preserve year, month and week precision. |
| Basel (10) | `src/extraction/geographical.py`: `extract_georeferences`, `geocode_dateline`; `geocoder.py`: `geocode_place`, `geocode_query_place` | spaCy GPE/LOC/FAC, local GeoNames, context-sensitive ambiguity and caching, historical country names, Persian Gulf alias. PLACES is withheld from extraction. |
| Baraa (11) | `src/extraction/embeddings.py`: `normalize_text`, `document_text`, `embed_articles`, `embed_query` | Shared pinned MiniLM and tokenizer, 384 dimensions, title first, 256 word-piece limit, batches, absent vector for blank text. |
| Ali (12–14) | `src/indexing/mapping.json`, `geopoint.py`: `select_geopoint`, `indexer.py`: `build_index`, `_documents`, `_populate` | Analyzers, nested fields, dense vectors, geopoint fallback, bulk batches, item failures and exact corpus count. |

Pick article 1, BAHIA COCOA REVIEW, from the original SGML. Follow its parser dictionary, then find its stored ID in Elasticsearch. Explain the February 16–22 temporal range and Salvador/Brazil context. The article's original PLACES labels remain available for evaluation and the third geopoint fallback. Follow the first nonempty text through tokenization and the vector field.

## 2. Trace a query through the services

| Owner | File and entry point | What to explain |
| --- | --- | --- |
| Ali (15) | `src/retrieval/autocomplete.py`: `autocomplete` | Edge n-grams 3–15, exact prefix first and fuzzy fallback, distinct titles, at most 10 suggestions. |
| Baraa (16) | `src/retrieval/query_analyzer.py`: `analyze_query` | Optional what/when/where, default reference date 1987-10-20, reuse of the two extractors, missing versus unresolved components and warnings. |
| Baraa (17–18) | `src/retrieval/query_builder.py`: `active_signals`, `build_search_query`, `build_semantic_query`, `build_temporal_query`, `build_spatial_query`; `ranking.py`: `collect_candidates`, `rank_candidates`, `search` | Independent candidate streams, 500 per active signal, union by ID, lexical rescoring, normalized BM25/cosine, Gaussian temporal/spatial scores and renormalized weights. |
| Ali (19) | `src/analytics/_filters.py`: `build_filters`; `georeferences.py`: `top_georeferences_with_warnings`, `top_reuters_places`; `timeline.py`: `daily_counts_with_warnings` | AND across active filters, country or resolved place identity on nested mentions, reverse-nested parent counts, daily histogram including zeros. |
| Baraa (20) | `src/api/main.py`, `schemas.py` | Four REST routes, request and response validation, error translation, warnings, static frontend serving. |
| Basel (21) | `frontend/index.html`, `app.js`: `runSearch`, `loadMap`, `loadTimeline`, `updateSuggestions` | Search controls, autocomplete, results, map, chart, warnings, offline mock mode for development. |

Run the five contract examples using the populated local index. Q5 has no text, so A and B produce empty results with warnings, while C and D combine the temporal and spatial streams. Compare Q1 across A and C/D and read the publication date and point of an article that changed rank. Explain why analytics counts are independent of the ranked candidate union. Search returns approximate candidates from bounded streams, while analytics counts all articles matching its filters.

## 3. Trace the evaluation

- Basel (22), `evaluation/extraction_eval.py`: samples eligible Reuters PLACES articles with seed 42, removes the labels before prediction, compares normalized codes after prediction, and prepares 50 temporal articles with seed 43. Basel owns all 50 manual temporal annotations and the separate handout check, and reviews the existing Q1–Q15 tuples. Ali reviews uncertain temporal cases. Explain text-only versus text-plus-dateline country scores and manually reviewed temporal labels.
- Baraa (18, 23), `evaluation/training_tuning.py`, `retrieval_eval.py` and `retrieval_metrics.py`: prepares separate training rankings and a blinded pool, judges the full 210-pair training pool with Ali reviewing flagged cases and a spot check, and coordinates training-only grid measurement and parameter freezing. Validates separate evaluation tuples, retrieves top 100 per variant, pools top 20, deduplicates by query/article ID, validates completed judgments and calculates the three required metrics. Explain the pool-dependent denominator and unjudged grade 0.
- Ali (24), `evaluation/distribute_judgments.py` and `evaluation/judgments/README.md`: coordinate the common 0/1/2 rubric, review Baraa's training judgments and judge the complete final pool after parameters are frozen. Baraa reviews flagged final cases and a spot check. Preserve first passes and adjudications. Compare variants and analyze three actual failures.
- Baraa (25): record full rebuild, service and test evidence, conduct reciprocal review and walkthrough.
- Basel (26) and Ali (27): use measured evidence in the 8–12 page report, 10-minute presentation and live demo. Cite the data, models, libraries and AI assistance, and record individual contributions.

## 4. Cross-review checklists

### Baraa reviews Ali

- [ ] Run the documented environment setup and check all pinned versions and the local server configuration (7).
- [ ] Verify English analysis and the handout example using `_analyze`; inspect nested, date, geographic and vector fields (12).
- [ ] Exercise each geopoint fallback and check why article 1 resolves to Brazil despite its Reuters label (13).
- [ ] Review preflight, bulk size, item-failure logging, exact ID count and rebuild isolation. Inspect GeoNames checksum provenance and the rerun test (14).
- [ ] Run `co`, `coc`, `cocao`, `opec oil`; examine the exact/fuzzy fallback and deduplication (15).
- [ ] In a disposable index, verify that a repeated place mention contributes one parent article, and check the 237-day histogram, place identity filters and unresolved-filter behavior (19).
- [ ] Compare snapshot-dependent map fixtures against the agreed GeoNames snapshot; investigate differences using independently counted parents, not by replacing expected values without explanation.
- [ ] Review actual judgment completeness, dispute resolution and failed-query analyses when available (24). Check slide timing and demo commands (27).

### Ali reviews Basel

- [ ] Check all 22 SGML files, 21,578 document IDs, malformed dates, missing fields and author handling (8).
- [ ] Check February 22, the week ended February 22, last year, early January and explicit reference date behavior. Inspect normalization errors rather than assuming all mentions are correct (9).
- [ ] Verify Salvador, Georgia and Persian Gulf, cache keys and offline data attribution. Check that raw PLACES is absent from extraction inputs; review the recorded gazetteer checksum (10).
- [ ] With the real API, run all five example buttons, switch variants, type an autocomplete prefix, clear the form while a response is pending, and verify map/chart/warnings including partial and failed queries (21).
- [ ] Confirm the saved 500 sampled IDs, prediction-before-label sequence, separate dateline comparison and country-code normalization. Confirm all 50 temporal annotations actually have human review before scoring (22).
- [ ] Check the report against the course handout and measured evidence (26).

### Basel reviews Baraa

- [ ] Check AGENTS.md interfaces against producers and consumers (6).
- [ ] Run real MiniLM inference for documents and queries, including normalization, batching, truncation, vector length and empty text (11).
- [ ] Normalize Q1–Q5, explicit relative dates, unresolved components and omitted fields with the real geocoder and temporal normalizer (16).
- [ ] Inspect A/B/C/D stream construction, especially absence of forbidden streams; check title boosting, deduplication, complete-union rescoring, missing fields, scales and deterministic ties (17–18).
- [ ] Exercise Q5, partial warnings, 422 invalid requests, 503 unavailable backend and all response schemas with the real HTTP server (20).
- [ ] Verify metric formulas against a hand-calculated example. Confirm training labels, frozen parameters and complete evaluation labels before reporting measured effectiveness (23).
- [ ] Reproduce SCRUMIR-25 evidence, inspect any integration fixes, and witness the rebuild and walkthrough (25).

## 5. Questions for the lecturer's demo

| Question | Explanation to be able to give |
| --- | --- |
| Why Elasticsearch? | One index supports inverted-index BM25, vector search, typed dates, spatial operations and nested aggregations. |
| Why different processing for BM25 and MiniLM? | English analysis removes stop words and stems lexical terms. MiniLM consumes consistently normalized natural-language text with its own tokenizer. |
| Why use `nested` for georeferences? | Each name, country and coordinate must belong to the same mention. A reverse-nested aggregation counts parent articles. |
| What happens when a place is ambiguous? | The geocoder uses article/date-line evidence and an offline gazetteer, with context-sensitive cache keys and historical aliases. Unresolved query places generate warnings. |
| Why separate georeferences from geopoint? | Multiple extracted mentions support analytics; one representative coordinate supports spatial ranking. The PLACES fallback is allowed only for the representative point. |
| How are time and distance scored? | Days to the nearest inclusive date bound, and great-circle distance in km; Gaussian decay `exp(-0.5 * (distance / scale)^2)`. The frozen D19 scales are 7 days and 500 km after the 21 December training reassessment. |
| Why separate candidate unions? | Each retrieval variant must be evaluated using only its own allowed signals. Including a semantic candidate in A or C would invalidate the comparison. |
| How does Q5 work? | No BM25 or query embedding is available; C/D retrieve publication-date and point candidates. A/B return no ranks. |
| How are missing signals handled? | Missing query components remove corresponding weights and the others are renormalized; missing requested document fields score zero on those signals. |
| Why can timeline counts differ from search totals? | Analytics matches all articles satisfying its query filters. Search ranks a bounded union of candidates by soft scores. |
| How is MAP calculated? | Relevant grades 1 and 2 contribute precision at their ranks up to 100, divided by relevant articles in the judged pool; average over 15 queries. |
| Why keep graded nDCG? | Grade 2 gains three, grade 1 gains one, and later ranks are discounted. Divide by the ideal ranking's DCG. |
| What are the limitations? | MiniLM truncates long texts and has one vector per article; place/time extraction can misresolve phrases; representative geopoints approximate geography; candidate and judgment pools limit recall and evaluation coverage. Explain actual measured errors from the report. |

All three teammates must demonstrate a rebuild or witness it, run the four routes, explain their own and each other's modules, and record their reciprocal reviews. Human reviews and the live walkthrough remain open until the teammates complete them.
