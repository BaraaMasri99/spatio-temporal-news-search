# AGENTS.md — complete IR project contract

**Project:** Smart Spatio-Temporal Document Retrieval (`SCRUMIR-1` through `SCRUMIR-27`)

**Owner of project-wide decisions:** Baraa, delegated by Basel and Ali

**Status:** Final project contract, 11 December 2026, with manual evaluation responsibilities updated 20 December 2026. This is the sole source of truth for project-wide instructions. It is self-contained for teammates who upload only this file and their assigned task to a standalone AI conversation.

## Instructions for every teammate and AI assistant

Read this whole file **and the assigned task's acceptance criteria** before implementation. This file includes the shared requirements, so it can be used without Jira, GitHub, prior conversations, an IDE extension, or connected tools. If repository access or a dependent teammate's source code is unavailable, ask the teammate to provide the relevant code or interface before integrating; do not guess at an implementation. Keep the field names, interfaces, route shapes, and evaluation rules here consistent across modules. **Do not independently change shared interfaces, dependencies, architecture, or evaluation rules; get Baraa's approval first**, then update this file before dependent code is merged. Do not silently create a different schema or API. Keep source Reuters files untouched. Implement the smallest understandable solution that meets the course requirements; avoid unnecessary abstractions and dependencies. Explain decisions and code to the teammate, and have them test and review it before merge. Every teammate must be able to explain their own work and the other modules at the demo.

## Project overview and architecture

The goal is a search engine over 21,578 Reuters articles from 1987 that answers **what** (keywords/meaning), **when** (publication and event dates), and **where** (places/coordinates). The indexing pipeline parses and enriches all raw SGML articles, then builds one Elasticsearch index. The query pipeline normalizes user text/time/place, retrieves and ranks articles from that index, and returns search, autocomplete, geographic analytics, and timeline data through FastAPI to a simple frontend. The query analyzer reuses the document temporal and geographic extraction logic. Do not add a separate database or distributed architecture without Baraa's approval.

## 1. Fixed course requirements

- Input is **Reuters-21578, Distribution 1.0** at `data/raw/reuters-21578/`: 22 SGML files, 21,578 articles, latin-1, malformed markup, HTML entities, BRIEF and UNPROC articles. Index every article. Report missing title, body, and dateline counts.
- Use Elasticsearch with explicit settings/mapping: English title analyzer, `title.autocomplete` edge n-grams 3–15, `title.keyword`, custom content analyzer (`html_strip` char filter, standard tokenizer, lowercase, English stop words, length filter removing tokens under 3 characters, Porter or kstem stemmer), nested authors/temporal expressions/georeferences, date, `geo_point`, `dense_vector`, and keyword places/topics. Save `_analyze` evidence, including the handout's `Showers continued throughout the week in <b>Bahia</b>` example and expected tokens `[shower, continu, throughout, week, bahia]` when using Porter stemming.
- Resolve article time expressions against each article's publication date. Extract places with NER and geocode them. Representative article geopoint uses: geocoded dateline → most frequent body place → first PLACES country centroid → missing.
- Expose **four services**: typo-tolerant title autocomplete, ranked retrieval, top 10 georeferences, and daily document counts. Autocomplete starts at 3 characters, returns at most 10 titles, and must demonstrate `co` → none, `coc` → cocoa titles, `cocao` → cocoa titles despite the typo, and `opec oil` → OPEC/oil titles. Document the fuzzy match query or completion-suggester choice.
- Retrieval variants: **A** BM25; **B** BM25 + semantic; **C** BM25 + temporal + spatial; **D** all four. Demonstrate Q1–Q5 from the handout and explain a ranking change caused by time or place.
- Evaluate place extraction on at least 500 randomly sampled articles against Reuters PLACES, and time extraction against 50 manually annotated articles. Use 15 retrieval queries including Q1–Q5; pool/deduplicate top 20 from each variant; judge 0/1/2; report Precision@10, MAP, and nDCG@10 for A–D, plus three failed-query analyses.
- Final delivery includes a clean rebuild README, 8–12 page report, 10-minute presentation, live demo, cross-review, citations, contribution statement, and AI-use disclosure.

## 2. Stack, paths, and ownership

| Area | Contract | Owner / Jira |
| --- | --- | --- |
| Runtime | Python 3.11; single-node Elasticsearch **8.19.26** in Docker Compose; compatible `elasticsearch` Python client major version 8; FastAPI for the HTTP server. Pin **all** Python dependencies to exact versions in `requirements.txt`, test compatibility together, and document startup/rebuild in `README.md`. If a pinned combination fails, fix it and record the tested versions before implementation depends on it. | Ali 7; Baraa 20 |
| Data | `data/raw/reuters-21578/` is immutable. Generated JSONL goes in `data/processed/`; geocoder/model caches go in `data/cache/`. Do not commit generated data or credentials. | All |
| Parser and NLP | `src/parsing/` and temporal/geographical/geocoder modules in `src/extraction/`. | Basel 8–10 |
| Embeddings | `src/extraction/embeddings.py`. | Baraa 11 |
| Mapping and indexer | `src/indexing/mapping.json`, `indexer.py`, `geopoint.py`. Index name: `reuters21578`. | Ali 12–14 |
| Search and API | `src/retrieval/` and `src/api/main.py`; Ali owns autocomplete. | Ali 15; Baraa 16–18, 20 |
| Analytics and UI | `src/analytics/` and `frontend/`. Use a simple static HTML/JavaScript interface served by FastAPI; show results, a map, and a daily chart. | Ali 19; Basel 21 |
| Evaluation and delivery | `evaluation/`, `tests/`, report and slides. | Basel 22, 26; Baraa 23, 25; Ali 24, 27 |

The five epics are SCRUMIR-1 foundation (Baraa), -2 parsing/NLP (Basel), -3 mapping/indexing (Ali), -4 search/API/UI (Baraa), and -5 evaluation/delivery (Baraa). The task ownership and acceptance summaries below are included so this file works without Jira access. An assigned Jira task may contain more detail; read it when available and preserve its acceptance criteria.

| Jira | Owner | Task and minimum acceptance evidence |
| --- | --- | --- |
| SCRUMIR-6 | Baraa | Repository conventions and this shared contract; agreed article/query/API shapes, sample example, branches and review rules. |
| SCRUMIR-7 | Ali | Docker Compose Elasticsearch, environment example, exactly pinned compatible dependencies, connection smoke test, startup steps. |
| SCRUMIR-8 | Basel | Parse 22 latin-1 SGML files tolerantly; 21,578 documents; BRIEF/UNPROC; missing-field counts; authors with no invented email. |
| SCRUMIR-9 | Basel | Temporal extraction and normalization against publication date; ranges and relative dates; tests including last year and week ended February 22; reusable query normalization. |
| SCRUMIR-10 | Basel | GPE/LOC/FAC extraction, offline GeoNames with context and cache; Salvador/Georgia ambiguity; reusable query geocoder. |
| SCRUMIR-11 | Baraa | Same pinned MiniLM model for document and query embeddings; 384 dimensions, batching, empty text, input limit and tests. |
| SCRUMIR-12 | Ali | Separate explicit mapping/settings, analyzers, nested/date/geo/vector fields; save `_analyze` evidence; coordinate vector and range types. |
| SCRUMIR-13 | Ali | Representative geopoint fallback and `geopoint_source`, testing each case. |
| SCRUMIR-14 | Ali | Rerunnable bulk pipeline integrating parser/extractors/embeddings/mapping; batches 500–2,000, failure log, 21,578 indexed count. |
| SCRUMIR-15 | Ali | Typo-tolerant title autocomplete, 3-character minimum, top 10, `co`/`coc`/`cocao`/`opec oil` examples. |
| SCRUMIR-16 | Baraa | Shared optional text/time/place query analyzer; reuse Basel's extractors; Q1–Q5; unresolved-component warnings. |
| SCRUMIR-17 | Baraa | BM25 and semantic retrieval variants A/B, candidate selection restricted to permitted signals, empty-text behavior. |
| SCRUMIR-18 | Baraa | Temporal/spatial Gaussian ranking and C/D, signal scaling, missing fields, training-only tuning, Q1–Q5 top 10 and ranking-change evidence. |
| SCRUMIR-19 | Ali | Nested top-10 place counts by distinct document, PLACES comparison, daily date histogram with optional query tuple; map/chart responses. |
| SCRUMIR-20 | Baraa | Four FastAPI services and schemas, request validation, warnings/errors, integration tests. |
| SCRUMIR-21 | Basel | Text/time/place UI, autocomplete, ranked results, map, timeline; warnings displayed; mock then real API tests. |
| SCRUMIR-22 | Basel | ≥500 sampled country extraction precision/recall/F1 against held-out PLACES; Basel annotates 50 temporal articles and the separate handout check; errors/results. |
| SCRUMIR-23 | Baraa | 15 evaluation tuples including Q1–Q5 (reviewed by Basel), top-20 A–D pools, Baraa's training 0/1/2 judgments and training-only tuning, support Ali's final judgments, Precision@10/MAP/nDCG@10. |
| SCRUMIR-24 | Ali | Coordinate the common rubric, complete final judgments, review ambiguous training judgments with Baraa, compare variants and analyze three failed queries. See the manual ownership in section 7. |
| SCRUMIR-25 | Baraa | Clean full rebuild, four services, required examples, reciprocal review and team walkthrough. |
| SCRUMIR-26 | Basel | Coordinate 8–12 page report with design, errors, mapping evidence, weights, metrics, contributions, citations and AI-use disclosure. |
| SCRUMIR-27 | Ali | Coordinate 10-minute slides and live demo; all three rehearse all modules and verify README rebuild instructions. |

Elasticsearch's official 8.19 Docker docs show the pinned `8.19.26` image. The 8.x Python client is compatible with an 8.x server, subject to testing the selected package versions together. See [Docker image](https://www.elastic.co/guide/en/elasticsearch/reference/8.19/docker.html) and [client compatibility](https://www.elastic.co/docs/reference/elasticsearch/clients/python).

Repository layout: root `README.md` holds grader rebuild instructions; `.env.example` names configuration without secrets; `requirements.txt` pins Python dependencies; `docker-compose.yml` starts Elasticsearch; this `AGENTS.md` is the only project contract. `data/raw/reuters-21578/` contains the untouched SGML/DTD/original README; `data/processed/` and `data/cache/` hold rebuildable outputs. `src/parsing/reuters_parser.py` parses; `src/extraction/{temporal,geographical,geocoder,embeddings}.py` enrich; `src/indexing/{mapping.json,indexer.py,geopoint.py}` maps/indexes; `src/retrieval/{query_analyzer,query_builder,autocomplete,ranking}.py` handles search; `src/analytics/{georeferences,timeline}.py` aggregates; `src/api/main.py` serves HTTP. `frontend/` holds the web page; `evaluation/{queries.json,judgments/,extraction_eval.py,retrieval_eval.py}` holds evaluations; `tests/` holds focused tests. `docs/Project/` contains the original course handout, not a second contract.

## 3. Article contract and Python handoffs

Parser output is one Python `dict` per article. Use `id` as a **string** from `NEWID` and as Elasticsearch `_id`. `title`, `content`, and `dateline` are strings, using `""` when absent. `places` and `topics` are lists of original Reuters labels, using `[]` when absent. `date` is `YYYY-MM-DDTHH:MM:SS` from the source, with **no invented timezone**. `authors` is a list of `{first_name, last_name, email}`; missing email is JSON `null` / Python `None`. Do not invent names or email addresses.

An enriched article preserves every parser field and adds:

| Field | Shape and rule |
| --- | --- |
| `temporal_expressions` | List of `{text, value, start, end}`. `value` preserves the handout's normalized precision, such as `1987-02-22` for a day or `1986` for “last year.” `start`/`end` are inclusive `YYYY-MM-DD` bounds for searching; a point has equal bounds. For a week range, use its start date as `value` and preserve both bounds. `value` may also be a month such as `1987-02`, so the mapping must accept year, month and full-date values in `value`. |
| `georeferences` | List of `{text, location: {lat, lon}, country}`. Coordinates are WGS84 decimal degrees. `country` is a normalized country label; omit unresolved names. Keep duplicate mentions if frequency matters for geopoint choice, but analytics must count distinct documents. Extract and disambiguate from article text and dateline without consulting Reuters PLACES labels. `country` is a lowercase English label as of 1987 (`soviet union`, `west germany`, `zaire`) and is `null` for continents and seas without a country. The dateline is context only and is not itself a georeference; the geopoint geocodes it separately. Surface forms are kept, so `U.S.` and `United States` are separate `text` values. |
| `geopoint` | `{lat, lon}` or `null`, chosen by the fixed fallback order above. |
| `geopoint_source` | `dateline`, `body`, `places_centroid`, or `null`. |
| `content_vector` | 384 floating-point numbers for indexed text articles; `null` before embedding or for truly empty title+content. Do not send `null` to Elasticsearch if the vector field rejects it. |

The **logical public interfaces** below are the handoffs; helpers and dependency injection may be added without changing their output shapes:

| Module | Call → result |
| --- | --- |
| `src.parsing.reuters_parser` | `parse_reuters(directory: Path) -> Iterator[dict]` → parsed articles; report counts separately |
| `src.extraction.temporal` | `extract_temporal(text: str, reference_date: str) -> list[dict]` → temporal expressions |
| `src.extraction.geographical` | `extract_places(text: str) -> list[str]` → candidate place names |
| `src.extraction.geocoder` | `geocode_place(name: str, context: dict) -> dict | None` → `{lat, lon, country}` |
| `src.extraction.temporal` (added) | `extract_article_temporal(article: dict) -> list[dict]` → title + body expressions for the indexer; `normalize_query_time(text: str, reference_date: str | None = None) -> dict | None` → `{start, end}` or `None` when unresolved |
| `src.extraction.geographical` (added) | `extract_georeferences(articles: Iterable[dict]) -> Iterator[list[dict]]` → one `georeferences` list per article, batched; `geocode_dateline(article: dict, places: Iterable[str]) -> dict | None` → dateline `{lat, lon, country}` for the geopoint's first fallback |
| `src.extraction.geocoder` (added) | `geocode_query_place(place: str) -> dict | None` → `{lat, lon, country}` or `None` when unresolved; accepts qualifiers such as `Paris, Texas` |
| `src.extraction.embeddings` | `embed_texts(texts: list[str]) -> list[list[float]]` → 384-dimensional vectors |
| `src.indexing.geopoint` | `select_geopoint(article: dict) -> tuple[dict | None, str | None]` → point/source |
| `src.indexing.indexer` | `build_index(raw_dir: Path, index_name: str) -> int` → indexed count |
| `src.retrieval.query_analyzer` | `analyze_query(query: dict) -> dict` → normalized query below |
| `src.retrieval.query_builder` | `build_search_query(query: dict, variant: str) -> dict` → Elasticsearch query |
| `src.retrieval.ranking` | `search(query: dict, variant: str, limit: int) -> dict` → API search response |
| `src.retrieval.autocomplete` | `autocomplete(prefix: str) -> list[str]` → up to 10 titles |
| `src.analytics.georeferences` | `top_georeferences(query: dict | None) -> list[dict]` → place counts |
| `src.analytics.timeline` | `daily_counts(query: dict | None) -> list[dict]` → daily buckets |

Import modules with the `src.` prefix from the repository root. Importing a module must not start Elasticsearch or download a model. Use the same temporal normalizer and geocoder for document and query processing.

**Using the SCRUMIR-9/10 extractors** (proposed with SCRUMIR-10; Baraa to approve the `(added)` rows and the `country` rules above). The query analyzer turns a `None` from `normalize_query_time` or `geocode_query_place` into the unresolved-input warning. The place modules need the GeoNames extract in `data/cache/`: run `python -m src.extraction.geocoder` once (downloads about 400 MB), or preferably copy `gazetteer.tsv` and `gazetteer_info.json` from Basel so that everyone uses the same snapshot. Extracting places for all 21,578 articles takes about 10 minutes. Top places counts each `text` separately unless the analytics module merges names such as `U.S.` and `United States`.

**Illustrative handoff example** (the text is shortened from the handout, not an expected full parser output):

Machine-readable copies for parser, enrichment, Q1, and search response handoffs are in `tests/fixtures/`. They are illustrative contract examples, not measured NLP output or relevance judgments.

```json
{
  "id": "1", "title": "BAHIA COCOA REVIEW", "content": "Showers continued in the Bahia cocoa zone. Arrivals for the week ended February 22 were 155,221 bags.",
  "date": "1987-02-26T15:01:01", "dateline": "SALVADOR, Feb 26",
  "places": ["el-salvador", "usa", "uruguay"], "topics": ["cocoa"], "authors": [],
  "temporal_expressions": [{"text": "the week ended February 22", "value": "1987-02-16", "start": "1987-02-16", "end": "1987-02-22"}],
  "georeferences": [{"text": "Bahia", "location": {"lat": -12.29, "lon": -41.70}, "country": "brazil"}],
  "geopoint": {"lat": -12.9777, "lon": -38.5016}, "geopoint_source": "dateline", "content_vector": null
}
```

The Salvador dateline refers to Brazil despite the article's `el-salvador` label; resolve it using dateline/body context, without using PLACES to decide the extracted georeference. PLACES may be used **only** for the required third fallback when selecting the article's representative `geopoint` and as held-out evaluation labels. A date range for “last year” in a 1987 article is 1986-01-01 through 1986-12-31. Preserve the original expression for error analysis.

## 4. Extraction, embeddings, and indexing rules

- **Time:** extract from title and body. Preserve the exact surface text and normalize relative to the article date. Test `February 22`, `early January`, `last year`, and `the week ended February 22` (1987-02-16 to 1987-02-22 for the handout article). For user queries, accept an optional `reference_date`; if absent, use **1987-10-20** (the last collection date) for phrases such as “last week.” Explicit years in the query override that anchor. A failed normalization is omitted from normalized results, not replaced by today's date.
- **Place:** use spaCy GPE/LOC/FAC candidates (choose and pin `en_core_web_lg`, the handout's suggested model) with an **offline GeoNames gazetteer** and local persistent cache. Normalize names and disambiguate using dateline and article text, never Reuters PLACES labels. Cache by normalized name **plus context**, record unresolved/ambiguous cases, and check Salvador (Brazil versus El Salvador) and Georgia (state versus country). Add a documented local alias/region entry if GeoNames alone does not resolve **Persian Gulf**; verify place coverage for all Q1–Q5 before integration. Record the exact GeoNames download file, snapshot date, checksum, and [GeoNames attribution/license](https://www.geonames.org/) in the README/report. Keep GeoNames files in `data/cache/` or document a reproducible download; do not commit large downloaded files.
- **Embeddings:** `sentence-transformers/all-MiniLM-L6-v2`, 384 dimensions, cosine similarity. Use the **same model and tokenizer** for documents and queries. Normalize Unicode/whitespace consistently after parsing; do not stem, strip stop words, or manually lowercase embedding inputs. Encode `title + "\n" + content` for documents and only the query text for user queries. The [model card](https://huggingface.co/sentence-transformers/all-MiniLM-L6-v2) says inputs longer than **256 word pieces are truncated by default**. Keep the title first and use the model's default truncation of the remainder; document this limitation and count truncated articles. Start with one vector per article and do not add chunking unless a measured experiment justifies it. Batch documents, skip vectors for truly empty text, and pin the model repository revision to a commit SHA where practical; record that SHA and the tested package versions in the README/report.
- **Mapping:** explicit settings and types from the handout, saved as separate `src/indexing/mapping.json`. Keep the names in this file. Map publication `date` with `yyyy-MM-dd'T'HH:mm:ss`. Store temporal `value`, `start`, and `end` as dates; use Elasticsearch's [`strict_date_optional_time`](https://www.elastic.co/guide/en/elasticsearch/reference/8.19/mapping-date-format.html) for `value` so it accepts the handout's year-only `1986` as well as full ISO dates. Store georeferences nested with `text` (keyword plus text), `location` (`geo_point`), and `country` (keyword). Set `content_vector` to `dense_vector`, `dims: 384`, `similarity: cosine`. Set the mapping before indexing; do not rely on dynamic field inference.
- **Bulk indexer:** rebuild only the `reuters21578` index, in batches of 500–2,000. Log item failures; verify exactly 21,578 documents. Re-running the rebuild must not duplicate documents. Never delete other indices.

## 5. Query and HTTP API contract

The query tuple is `{ "text": "...", "time": "...", "place": "..." }`; each field is **optional** and may be an empty string. Normalize omitted fields to `""`. `/search` may also receive `variant` (`A`/`B`/`C`/`D`, default `D`), `limit` (default 10, maximum 100), and `reference_date` (`YYYY-MM-DD`). The analyzer preserves the normalized strings and adds `time_range: {start, end} | null`, `place_location: {lat, lon} | null`, and `warnings: list[str]`. Unknown time/place produce `null` **and a warning identifying the unresolved input**. Exclude only that failed signal; proceed with remaining usable signals. If no usable signal remains, `/search` returns HTTP 422 with `warnings` and a clear error. Analytics with supplied filters uses the same policy; `{}` means the whole index. Do not silently broaden a filtered analytics request to the whole index when its only filter failed.

| Service | Request | Response shape |
| --- | --- | --- |
| Autocomplete | `GET /autocomplete?q=coc` | `{"suggestions": ["BAHIA COCOA REVIEW"], "warnings": []}`; below 3 chars, `[]`; max 10 distinct titles |
| Search | `POST /search` with query tuple and optional controls | `{"total": 1, "results": [{"id": "1", "title": "BAHIA COCOA REVIEW", "date": "1987-02-26T15:01:01", "snippet": "Showers...", "score": 1.23, "geopoint": {"lat": -12.9777, "lon": -38.5016}}], "warnings": []}` |
| Top places | `POST /georeferences` with any subset of the query tuple, or `{}` for the whole index | `{"places": [{"name": "Bahia", "count": 1, "location": {"lat": -12.29, "lon": -41.70}}], "warnings": []}`; max 10, `count` is distinct documents |
| Timeline | `POST /timeline` with any subset of the query tuple, or `{}` for the whole index | `{"buckets": [{"date": "1987-02-26", "count": 1}], "warnings": []}`; one bucket per day, including zero-count days across the collection interval |

All responses are JSON UTF-8 and include `warnings` (an empty array when there are none). A malformed or unusable request returns HTTP 422 with `{"error": "...", "warnings": [...]}`; Elasticsearch unavailability returns HTTP 503 with the same error shape. The frontend displays warnings and errors beside the results, map, or timeline. Implement top places with a **nested + terms aggregation** on `georeferences.text`, using `reverse_nested` parent counts (or an equivalent distinct-parent method) so duplicate mentions in one article count once; compare counts with Reuters PLACES label counts and display the results on a map. Implement timeline with `date_histogram` and `calendar_interval: "1d"`; allow the optional query tuple and plot daily counts from 26 February through 20 October 1987. The frontend must call these exact routes and display the four service outputs. Index-time dates have no timezone because the source gives none; do not silently convert them to local time.

Required search examples from the handout, which the API and UI must accept:

| ID | `text` | `time` | `place` |
| --- | --- | --- | --- |
| Q1 | `cocoa harvest` | `February 1987` | `Brazil` |
| Q2 | `oil prices OPEC` | `last week of March 1987` | `Persian Gulf` |
| Q3 | `interest rates` | empty | `Tokyo` |
| Q4 | `grain exports` | `April 1987` | empty |
| Q5 | empty | `15 June 1987` | `London` |

### Analytics filters and API handoff (SCRUMIR-19)

Both analytics services use `analyze_query` through `src.analytics._filters`.
None, {} and all-blank tuples select the whole collection. Combine active
components with AND across all parent articles. Text uses `multi_match`
over title and content (any analyzed term). Time filters the inclusive
publication dates without timezone conversion. No ranking, semantic scoring
or candidate limit applies.

Place filters use nested `georeferences`. Countries match the normalized
`country` label. Cities and regions require an explicit mention with the
resolved `location` and country (including null) on the same nested object.
Allow only geo_point storage precision tolerance. Region points imply no
boundary membership. Unsupported identities follow the unresolved-input
policy. Analytics uses neither a proximity radius nor the ranking scale.

Keep the list interfaces in section 3. For HTTP responses call
`src.analytics.georeferences.top_georeferences_with_warnings(query)` or
`src.analytics.timeline.daily_counts_with_warnings(query)` once. Each accepts
`dict | None` and returns the corresponding section 5 response dictionary.
Skip unresolved components and retain warnings. If none of the supplied
filters resolves, catch `src.analytics._filters.UnresolvedFilters` before
`ValueError` and return HTTP 422 with `str(exc)` as error and `exc.warnings`.
Other input validation errors use 422 with empty warnings. Elasticsearch
unavailability and timeouts propagate for HTTP 503 handling.

## 6. Ranking and evaluation contract

Candidate selection and scoring are **variant-specific**. For each usable signal, collect up to **500** candidates from the full index, union by article ID within that variant, and rerank that variant's union. BM25 uses `title^3`, `content^1`; semantic uses kNN over `content_vector`; time selects the 500 publication dates closest to the query point/range; place selects the 500 nearest representative `geopoint`s. The time/place streams must be available even when BM25 finds no article. Increase a stream's 500 limit only after a documented coverage experiment and Baraa's approval; never introduce a forbidden signal into another variant's candidate set.

| Variant | Candidate streams and ranking signals | Text-free Q5 |
| --- | --- | --- |
| A | BM25 only; **no semantic/time/place candidate selection or score** | Empty result list; metric values 0 |
| B | BM25 + semantic only; no time/place candidate selection or score | Empty result list; metric values 0 because query embedding has no text |
| C | BM25 + temporal + spatial only; **no semantic candidate selection or score** | Union time and place candidates, then score those signals |
| D | BM25 + semantic + temporal + spatial | Union time and place candidates, then score those signals; no text embedding |

Collect only streams whose **query component resolved successfully**. An unresolved time/place adds a warning and removes that stream and score; a missing query text removes BM25 and semantic. If a variant has no usable permitted signal, it returns `total: 0`, `results: []`, and a warning explaining why. A/B on Q5 are such cases, even though C/D can answer Q5. `/search` itself returns 422 only if the request has no usable signal for **any** variant (for example, all fields empty or the only requested place cannot be resolved). For evaluation, an empty list contributes 0 to Precision@10, AP, and nDCG@10.

Score all candidates in a variant on its permitted active signals, including candidates originating in another allowed stream. Normalize nonnegative BM25 scores to 0–1 by min-max over that variant's candidates (all equal positive values → 1; all zero → 0). Normalize cosine similarity to `(cosine + 1) / 2` and use 0 for a missing vector. Temporal and spatial Gaussian scores are already 0–1, computed primarily from publication `date` and representative `geopoint` (optionally also nested expression/place fields). Starting scales are **7 days** and **500 km**. A date inside the query range has zero distance; outside it, measure to the nearest bound. Missing article title/content gives BM25 0; missing vector gives semantic 0; missing requested article geopoint gives spatial 0. The source has a publication date for every article; if indexing later admits a missing date, its temporal score is 0 and its approximation rule must be documented. Missing **query** components remove their weights and the remaining weights are renormalized. Sort by final score descending, then publication date descending, then numeric `id` ascending for deterministic ties.

Initial **experimental**, not final, D weights are BM25 **0.40**, semantic **0.30**, temporal **0.15**, spatial **0.15**. A/B/C use only their allowed weights and renormalize active signals. Tune weights and decay scales on a few separate training queries, record the final values, and freeze them before the 15 evaluation queries are judged. Never tune on evaluation judgments. Compare A–D using the same test queries and judgment rubric, while keeping each variant's candidate selection independent.

**Frozen selection (21 December 2026):** D19 uses BM25 **0.30**, semantic **0.30**, temporal **0.20**, spatial **0.20**, with **7 days** and **500 km** decay scales. On the 210 reassessed training labels, D19 uniquely maximized mean nDCG@10 at **0.610925** (D27: **0.582034**, initial D01: **0.532965**). The previous D27 selection (0.600149 on the original labels) is preserved as historical evidence. The active selection, training tuples, methodology and source fingerprints are in `evaluation/tuning_record.json`; these parameters are fixed for the new final Q1–Q15 run.

## 7. Evaluation protocol

Use seed **42** to sample at least 500 articles **with Reuters PLACES labels** for country extraction evaluation; save sampled IDs and predicted countries. Extract and geocode without access to those labels. After predictions are fixed, normalize predicted countries and Reuters labels to the same country code scheme and compute micro and macro precision, recall, and F1; state how empty prediction/reference sets are counted. The PLACES-derived representative-geopoint fallback is a separate indexing rule and must never be included as an extraction prediction. Use seed **43** for 50 manually annotated articles to evaluate temporal detection and correct normalization, including the week ended February 22 → 1987-02-16 through 1987-02-22 example. Preserve annotations, counts, and error examples.

For retrieval, use the existing **15** query tuples including Q1–Q5, separate from all weight-tuning queries. For each query, take the top **20** results from each available variant, union by article ID, and judge the pool 0 = irrelevant, 1 = partly relevant, 2 = fully relevant to text/time/place. The same pooled labels apply to A–D. Treat unjudged documents as grade **0** and disclose that this makes the results pool-dependent. Evaluate each variant's top **100** ranks (or its entire shorter result list); disclose this depth as **MAP@100** alongside the handout's MAP requirement.

### Manual evaluation responsibilities (ownership swap approved 20 December 2026)

The original course handout, sections 5b, 6 and 7, requires training before evaluation, manual temporal annotations, pooled graded relevance judgments, metrics and each student's actual contribution and understanding. The assignment of primary annotators is a team decision.

| Primary owner | Manual responsibility | Independent reviewer |
| --- | --- | --- |
| Basel | Annotate the existing 50 seed-43 temporal articles plus the separate handout article (ID 1). Review and validate the existing Q1–Q15 tuples before final pooling. Ensure temporal annotations are complete and valid. | Ali reviews uncertain temporal expressions and disagreements. |
| Baraa | Coordinate the approved 210-pair AI-assisted T1–T4 training dataset, including 53 current decisions based on Arabic article summaries and 157 AI-origin grades (including 12 proposals approved as a batch). Tune and freeze parameters using this dataset alone. | Record actual review coverage; independent review and full-article verification remain pending for this training experiment. |
| Ali | Judge every pair in the final Q1–Q15 pool generated after the training-only tuning selection is frozen. Record uncertainty and article evidence. The final count is determined by that run (441 pairs was an experimental preview). | Baraa reviews flagged cases and a representative sample. |

Preserve existing query files, frozen training rankings, IDs, fingerprints and human work. The team must agree on a common relevance rubric before labeling. Final evaluation primary annotations must be genuine human work, with variant, rank and score hidden. Each designated reviewer examines all flagged or disputed cases and a small representative spot check to detect inconsistent judgments. Keep first-pass files unchanged, record reviewer proposals, evidence and agreed final answers in separate copies, and resolve disagreements before final scoring. Every teammate must understand and defend the evaluation methodology in the demo. See `evaluation/judgments/README.md` for the review procedure.

Baraa reported explicit professor approval for AI-assisted relevance evaluation. The original training experiment (146 AI-only grades, 64 Arabic-summary decisions, 166 grade-0 and 44 grade-1 labels) is preserved in `scrumir25audit`. On 21 December Baraa submitted 15 new individual decisions and approved 12 additional AI proposals as a batch. The adopted reassessment in `data/processed/retrieval_training/scrumir25reassessment/Baraa-final.csv` contains 144 grade-0, 62 grade-1 and 4 grade-2 labels: 53 current Arabic-summary decisions and 157 AI-origin grades. Independent human review and human full-article verification remain pending. The 210-pair pool and original evidence are preserved. Ali's current 509-pair final assignment is `data/processed/retrieval_eval/run02/assignments/Ali.csv`, with blank grades for human judgment. The previous 507-pair `run01` is historical evidence.

Use the completed training pool only to select weights and decay scales. Record the measured training result, review and freeze the selected ranking constants and matching tuning record before generating or judging the final evaluation pool. Keep the training and evaluation labels strictly separate. The existing preview is unsuitable for final judgment collection. Report the actual annotators, independent review coverage, adjudications and single-primary-annotator limitations.

- **Precision@10:** grades 1 or 2 are relevant. Divide the number of relevant articles in ranks 1–10 by 10; missing ranks count 0.
- **AP@100 / MAP@100:** grades 1 or 2 are relevant. For each query, sum `Precision@r` at relevant ranks `r ≤ 100`, divide by the total number of relevant articles in that query's judged pool (0 if that total is 0). MAP@100 is the mean of those 15 AP values. An empty variant result list has AP 0.
- **nDCG@10:** keep grades 0/1/2. Gain is `2^grade - 1`, discount is `log2(rank + 1)`, and ideal DCG sorts the judged pool by grade. If ideal DCG is 0, nDCG is 0. Missing ranks and unjudged articles have grade 0.

Report all three metrics for A, B, C, and D with these identical rules. Report top-10 results for Q1–Q5, one time/place ranking change, and three failed-query analyses. Show how D wins or loses against A. Record the final ranking weights/scales, candidate sizes, random seeds, pool sizes, label rubric, and limitations in the report.

## 8. Git, review, integration, and delivery

Create a branch from `main` named `<JIRA-KEY>-topic`. Open a pull request linked to the Jira issue, with changes, checks, and any contract impact. Another teammate reviews before merge. If a contract changes, update this file and every affected producer/consumer in the same PR. Do not merge a module that violates the shared shapes. Reciprocal final review: Baraa reviews Ali, Ali reviews Basel, Basel reviews Baraa (SCRUMIR-25).

Order integration by dependencies: environment and contracts → parser/extractors/embeddings/mapping → indexer → retrieval/analytics/API → frontend → evaluation/report/demo. Ali publishes the index rebuild command and 21,578 count; Baraa verifies all four API services; Basel verifies UI against real API responses. All three run or witness a clean rebuild and can explain every module before the demo. Each owner records evidence for their report section and cites the datasets, models, libraries, and AI assistance used.

Before a PR is accepted, the owner runs focused checks that exercise the task's acceptance criteria: parser count and malformed/BRIEF/UNPROC cases; temporal point/range cases; Salvador/Georgia/Persian Gulf place cases; vector dimension and truncation; mapping analyzer output; each geopoint fallback; rerunnable count of 21,578; autocomplete examples; all Q1–Q5 query shapes; per-variant signal isolation, warnings, empty results, and tie ordering; distinct-parent place counts; daily timeline with and without filters; evaluation formulas on a hand-calculated small example. Use real integration checks for cross-module handoffs and mock responses only before the real service is available. Record command and result in the PR. Do not claim compatibility, corpus coverage, accuracy, or metric values until measured. An AI-generated implementation must be understood, reviewed, and tested by its teammate before merge.

## 9. Decision record

Baraa approved Python 3.11, Elasticsearch 8.19.26, FastAPI, Docker Compose, the 384-dimensional MiniLM model used for both document and query embeddings, offline GeoNames with local cache and context-aware disambiguation, and binary relevance of grades 1 or 2 for Precision@10/MAP while nDCG@10 keeps grades 0/1/2. Dependency versions must be pinned and tested for compatibility. The **1987-10-20 default query reference date is a project-specific policy**, chosen because it is the final Reuters publication date; the handout does not require that anchor. The 0.40/0.30/0.15/0.15 weights and 7-day/500-km scales are initial experiments, not final values. Each variant's candidates and scores are restricted to its allowed signals. Warnings are required for unresolved query time/place. These decisions apply to all four Task 5 services, Q1–Q5, and variants A–D. No decision meeting is required; Jira cross-review and integration walkthrough still apply.
