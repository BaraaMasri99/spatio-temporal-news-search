# spatio-temporal-news-search
A smart spatio-temporal news retrieval system using Elasticsearch and NLP, combining keyword search, semantic similarity, temporal relevance, and geographic proximity to rank Reuters news articles, with interactive search, autocomplete, and data visualization.

## At a glance

Search 21,578 Reuters news articles from 1987 by **what** happened, **when** and **where**. For example: *cocoa harvest*, *February 1987*, *Brazil*.

![Search page with the query form, a map of the top 10 places and a chart of articles per day](docs/images/search-page.png)

*The page in mock mode, before a search. The places and daily counts are saved results from the whole collection.*

**Main features**

- **Four signals in one ranking:** keywords (BM25), meaning (MiniLM sentence embeddings), time and distance.
- **Time and place extraction:** phrases such as "last year" become dates, and place names become coordinates, using spaCy and an offline GeoNames gazetteer.
- **Autocomplete** that accepts typos: `cocao` still finds cocoa titles.
- **Map and timeline** of the articles, on a page with no JavaScript libraries.

| Variant | Signals used |
| --- | --- |
| A | Keywords |
| B | Keywords + meaning |
| C | Keywords + time + place |
| D | All four |

**Built with:** Python 3.11, Elasticsearch 8.19, FastAPI, spaCy, sentence-transformers, Docker Compose, HTML and JavaScript.

**How it works:** the Reuters files are parsed, enriched with dates, places and embeddings, and stored in one Elasticsearch index. FastAPI then serves search, autocomplete, places and timeline to the web page.

**Team:** Baraa Masri, Basel Lefdawi and Ali Hmoudah.

**Go to:** [Setup](#local-elasticsearch-setup-scrumir-7) · [Rebuild the index](#rebuild-the-reuters-index-scrumir-14) · [Ranking](#temporal-and-spatial-ranking-scrumir-18) · [REST API](#rest-api-scrumir-20) · [Evaluation](#retrieval-evaluation-scrumir-23) · [Search page](#search-and-analytics-page-scrumir-21)

To look at the page without installing anything, download the repository and open `frontend/index.html?mock` in a browser.

## Source data

The Reuters-21578, Distribution 1.0 collection is in `data/raw/reuters-21578/`. Its 22 SGML files, `lewis.dtd`, and original `README.txt` are kept together. The collection's README describes research-use terms and the required acknowledgment for published results.

## Team setup

Use [AGENTS.md](AGENTS.md) as the single self-contained project contract. Each teammate can give it to an AI assistant along with their assigned Jira task. The original course handout is in `docs/Project/`.

## One-command Windows development launcher

After the first-time setup below, open PowerShell in the repository root and
start the complete application with:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\start.ps1
```

You can also invoke the script by its full path from any working directory.
`-ExecutionPolicy Bypass` applies only to the launched PowerShell process.
The launcher checks `.venv`, the pinned packages and local model/gazetteer
files, finds Docker Desktop even when its CLI is outside PATH, starts Docker
if necessary, and waits for the healthy Elasticsearch container and the
21,578-document index. It starts the actual FastAPI app and checks the
frontend page, its JavaScript, and all four live API services before opening
the default browser.

| Service | URL |
| --- | --- |
| Frontend | <http://127.0.0.1:8000/> |
| FastAPI Swagger UI | <http://127.0.0.1:8000/docs> |
| Elasticsearch | <http://127.0.0.1:9200/> |

FastAPI serves the static frontend from `frontend/` on the same port as the
API. The launcher selects `index.html` when present, or opens `index.htm`
explicitly if that is the entry file. The frontend's relative API requests use
the same origin. A separate static HTTP server is unnecessary.

**Prerequisites:** Docker Desktop with Linux containers and Compose, Python
3.11 in the existing `.venv`, all pinned `requirements.txt` packages, the
team's GeoNames cache, the pinned MiniLM cache and the populated Reuters index.
Follow the setup, model and [index rebuild instructions](#rebuild-the-reuters-index-scrumir-14)
once to prepare these assets. The launcher uses the local Elasticsearch URL
and offline MiniLM cache for the application process.

For a different application port or to start without opening a browser:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\start.ps1 -Port 8001 -NoBrowser
```

Elasticsearch uses the fixed Compose port 9200. The launcher reuses its existing
application and automatically chooses a free loopback port if the default 8000
is occupied. An explicitly requested `-Port` must be free or already owned by
the launcher. Stop the launcher-owned application before switching ports. Use
`-StartupTimeoutSeconds 300` if Docker or the application needs more time.

### Shutdown

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\stop.ps1
```

This stops the launcher-owned FastAPI/frontend process tree and removes its
process-tracking state. Docker Desktop and Elasticsearch remain running.
To also stop the project's Elasticsearch Compose service while retaining its
volume and indexes, explicitly use:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\stop.ps1 -StopDocker
```

After a successful launch the script returns, and the app runs in the background.
Ctrl+C during startup cancels startup and cleans up the newly started application.
Use the stop command after startup. Startup diagnostics are in
`data/cache/launcher/backend.stdout.log` and `backend.stderr.log`.

### Launcher troubleshooting

- **Docker unavailable:** open Docker Desktop and ensure its Linux-container
  engine is running. The launcher checks the CLI in PATH and the standard
  per-user and system Docker Desktop installation directories.
- **Port in use:** run `netstat -ano` to identify the listener. Choose another
  application port with `-Port`, or close a conflicting application yourself.
- **Missing packages or caches:** follow the reported prerequisite error and
  the pinned environment, GeoNames and MiniLM setup below.
- **Elasticsearch unhealthy or index incomplete:** inspect the Compose and
  Elasticsearch logs and `data/processed/indexing/summary.json`. The launcher
  retains existing data and never automatically rebuilds the index, deletes
  indexes, removes volumes or installs Python dependencies.
- **Application failed to start:** read the launcher logs above. Retry after
  correcting the error. If a previous launcher process is still running,
  use `stop.ps1` and start again.

## Local Elasticsearch setup (SCRUMIR-7)

Run these PowerShell commands from the repository root. Install 64-bit Python
3.11 with the Windows Python launcher and start Docker Desktop with Linux
containers and Compose. Keep port 9200 free. Allow several GB of disk space
and internet access for the first image, package and model downloads.

### Prepare Python and configuration

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
python --version
python -m pip install -r requirements.txt
python -m pip check
if (!(Test-Path .env)) { Copy-Item .env.example .env }
```

Create the environment once and activate it in each new terminal. If PowerShell
blocks activation, use `.\.venv\Scripts\python.exe` in place of `python` for
every subsequent command. Both `.venv` and `.env` are ignored by Git.
The smoke test reads `ELASTICSEARCH_URL=http://127.0.0.1:9200` from `.env`.
An existing shell variable overrides the file. Changing the client URL does
not change Docker's port binding.

### Start and verify

```powershell
docker compose config
docker compose up -d
docker compose ps
Invoke-RestMethod http://127.0.0.1:9200/_cluster/health
python -m tests.elasticsearch_smoke
```

Wait for `healthy` in `docker compose ps` before running the last two commands.
The smoke test reads server information and cluster health. It exits with
code 0 for Elasticsearch 8.19.26 with green or yellow health, and 1 on failure.
Yellow means all primary shards are available but some replicas are unassigned.
A single node cannot host a replica of its own primary shard. Red fails the check.
This setup creates no application index and loads no Reuters articles.

**Local development only.** Authentication and TLS are disabled. The host
publishes HTTP only on `127.0.0.1:9200`. Local programs and containers on the
Compose network can access the service. Keep that network private and never
forward the port or bind it to all interfaces. The JVM heap is fixed at 1 GiB
for development. Docker needs additional memory beyond the heap.

### Shut down and troubleshoot

- Run `docker compose stop elasticsearch` to stop the project service.
  Restart with `docker compose up -d`. The project volume `esdata` preserves
  data across container recreation. Avoid `docker compose down -v`, which
  removes project volumes.
- If startup fails, check `docker compose logs --tail 80 elasticsearch` and
  Docker Desktop memory. For a port conflict, identify the listener with
  `Get-NetTCPConnection -LocalPort 9200` before taking any action.
- For connection errors, check the container status, `.env` and
  `$env:ELASTICSEARCH_URL`. For missing imports, check
  `python -m pip --version` points inside `.venv`. The spaCy wheel requires
  GitHub release access in addition to PyPI.

### Tested environment and model check

Verified on Windows with Python 3.11.9, pip 26.3.1, Docker Engine 29.4.0
and Compose v5.1.1. The [requirements file](requirements.txt) pins direct
and transitive packages for this environment. Other platforms are untested.

| Component | Tested versions and checks |
| --- | --- |
| Elasticsearch | Python client 8.19.3 connected to server 8.19.26 using python-dotenv 1.2.1. One node reported green health. |
| HTTP stack | FastAPI 0.128.0 and Uvicorn 0.40.0 imported together. API routes are outside this setup. |
| English NLP | spaCy 3.8.11 loaded en_core_web_lg 3.8.0 with NER. |
| Embeddings | sentence-transformers 5.2.0, transformers 4.57.3 and torch 2.9.1 loaded MiniLM and encoded one input. |

Optional model check after installation. The first run downloads the
[MiniLM snapshot](https://huggingface.co/sentence-transformers/all-MiniLM-L6-v2/tree/1110a243fdf4706b3f48f1d95db1a4f5529b4d41)
to the ignored project cache. Set `HF_HOME` again in new terminals before
loading the model. Windows may use extra disk space if symlinks are disabled.

```powershell
$env:HF_HOME = "$PWD\data\cache\huggingface"
python -c "import spacy; print(spacy.load('en_core_web_lg').pipe_names)"
python -c "from sentence_transformers import SentenceTransformer; model = SentenceTransformer('sentence-transformers/all-MiniLM-L6-v2', revision='1110a243fdf4706b3f48f1d95db1a4f5529b4d41'); print(model.max_seq_length, model.encode(['test']).shape)"
```

The first command using Python should list `ner`. The second printed
`256 (1, 384)` both online and from the offline cache. MiniLM truncates
long inputs to 256 word pieces and returns one 384-dimensional vector per input.

## Temporal extraction (SCRUMIR-9)

`src/extraction/temporal.py` finds time expressions in the title and body and
resolves them against the publication date. It is rule-based and uses only the
standard library. The module docstring lists its conventions and limits.

```python
from src.extraction.temporal import extract_article_temporal, extract_temporal, normalize_query_time

extract_temporal("the week ended February 22", "1987-02-26T15:01:01")
# [{'text': 'the week ended February 22', 'value': '1987-02-16', 'start': '1987-02-16', 'end': '1987-02-22'}]
extract_article_temporal(article)                # title and body of a parsed article
normalize_query_time("last week of March 1987")  # {'start': '1987-03-25', 'end': '1987-03-31'}
normalize_query_time("soon")                     # None: the caller adds the warning
```

`value` is `1986`, `1987-02` or `1987-02-22`, depending on the precision of the
expression. Run the tests with `python -m unittest tests.test_temporal -v`.

## Semantic embeddings (SCRUMIR-11)

`src/extraction/embeddings.py` loads [all-MiniLM-L6-v2](https://huggingface.co/sentence-transformers/all-MiniLM-L6-v2) lazily at pinned model revision `1110a243fdf4706b3f48f1d95db1a4f5529b4d41`. The same model encodes both article text and query text into 384-dimensional vectors. Model files are cached in `data/cache/models/` and are not committed. The first call needs the model to be available in that cache or downloadable from Hugging Face.

`embed_articles(articles, batch_size=32)` returns vectors aligned with input articles and a count of articles whose input exceeded the model's 256-word-piece limit. Empty title and body produce `None`; omit that field when indexing in Elasticsearch. `embed_query(text)` returns `None` for blank text. `embed_texts(texts, batch_size=32)` is the shared lower-level encoder for nonempty strings.

Both paths normalize Unicode with NFKC and collapse whitespace within each line. Article input puts the title before the body, separated by a newline. Query input contains only the text component. The model's tokenizer applies its 256-word-piece limit, including special tokens, so long articles keep the title and as much of the beginning of the body as fits. The module produces one vector per nonempty article. The indexer should sum the truncation counts across its batches.

The embedding tests use the SCRUMIR-7 requirements. The Windows test environment uses Python 3.11.15, sentence-transformers 5.2.0, transformers 4.57.3, torch 2.9.1, and tokenizers 0.22.2. Run the focused unit tests with `python -m unittest tests.test_embeddings`. To include real MiniLM inference, set `IR_TEST_REAL_EMBEDDINGS=1` (PowerShell: `$env:IR_TEST_REAL_EMBEDDINGS = "1"`) before running the same command. The real test checks document and query agreement, multiple batches, empty text, the actual tokenizer boundary, and cosine similarity.

A tokenizer pass over the 21,578 parsed Reuters articles found 3,933 inputs above the limit (18.2%) and one empty input. This measures preprocessing and tokenization coverage. The full embedding and indexing run belongs to SCRUMIR-14.

## Place extraction and geocoding (SCRUMIR-10)

`src/extraction/geographical.py` finds places with spaCy (`en_core_web_lg`
3.8.0; GPE, LOC and FAC entities). `src/extraction/geocoder.py` resolves them
offline with GeoNames. Its docstring explains how ambiguous names are decided.

```powershell
python -m src.extraction.geocoder        # once: downloads about 400 MB, builds data/cache/gazetteer.tsv
python -m src.extraction.geographical    # optional: whole collection plus a report, about 10 minutes
python -m unittest tests.test_geographical -v
```

```python
from src.extraction.geocoder import geocode_query_place
from src.extraction.geographical import extract_georeferences, geocode_dateline

extract_georeferences(articles)      # yields one `georeferences` list per parsed article, in batches
geocode_dateline(article, places)    # {'lat', 'lon', 'country'} or None, for the representative geopoint
geocode_query_place("Persian Gulf")  # {'lat': 27.0, 'lon': 51.0, 'country': None}; None if unresolved
```

`country` is a lowercase label as of 1987 (`soviet union`, `west germany`). It is
`None` for continents and for seas without a country. Decisions are kept in
`data/cache/geocode_cache.jsonl` by name and context, with a status of
`resolved`, `ambiguous` or `unresolved`.

**Data source.** Place data comes from [GeoNames](https://www.geonames.org/),
licensed under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). We used
`allCountries.zip` and `countryInfo.txt` from
<https://download.geonames.org/export/dump/>, snapshot of 2026-12-16:

| File | SHA-256 |
| --- | --- |
| `allCountries.zip` | `a8a4eec508ebb37449f989abceaa7a5214ec616f1419decc922d80f4968089ae` |
| `countryInfo.txt` | `79f8f59ea01cbb40438bf1856dd6c2ff201f03f8fc72d0530b2646aaf603ef04` |

GeoNames replaces these files daily, so a later download has other checksums and
may differ slightly. `data/cache/gazetteer_info.json` records what was used. To
work with identical data, copy `gazetteer.tsv` and `gazetteer_info.json` from a
teammate into `data/cache/` instead of building them.

## Mapping and analyzer checks (SCRUMIR-12)

[mapping.json](src/indexing/mapping.json) contains the index creation settings
and field definitions for `reuters21578`. With the local service running and
the virtual environment active, run from the repository root

```powershell
python -m tests.elasticsearch_smoke
python -m unittest -v tests.test_mapping
```

The tests create a unique `scrumir-12-test-<uuid>` index, load two fixtures
and synthetic data, then delete only that temporary index. They require
Elasticsearch 8.19.26 and permission to create and delete test indices.

The mapping uses one primary shard and zero replicas for local single-node
development. There is no redundant copy. Strict mapping rejects unknown fields.
Nested authors, times and places keep each object's properties together.
Publication timestamps have no timezone. Temporal values retain year, month
or day precision in the source. Use the inclusive start and end dates for ranges.
Both location fields use `geo_point`. The indexed cosine vector has 384 dimensions.

The English title analyzer stems words. The keyword subfield preserves the
full title. Autocomplete indexes lowercase prefixes of 3–15 characters,
then uses standard analysis at search time to keep query words whole.
Longer words have no full token in the prefix field. For place counts,
aggregate on `georeferences.text` and use `georeferences.text.analyzed`
for word searches.

Content analysis strips HTML, tokenizes with the standard tokenizer,
lowercases, removes English stop words, drops tokens shorter than three
characters and applies Porter stemming. For the handout input
`Showers continued throughout the week in <b>Bahia</b>`, the expected
and observed tokens were identical.

```json
["shower", "continu", "throughout", "week", "bahia"]
```

See [recorded _analyze requests and responses](docs/analyze-results.json)
for all examples, including token positions and offsets.

## Representative geopoint (SCRUMIR-13)

[select_geopoint(article)](src/indexing/geopoint.py) takes a parsed article
with its ordered, repeated `georeferences` from
[geographical.py](src/extraction/geographical.py). It returns a new
`({"lat": ..., "lon": ...}, source)` pair for the indexer's `geopoint` and
`geopoint_source` fields. It leaves the article and extraction predictions unchanged.

1. `dateline` uses Basel's `geocode_dateline` with only the dateline and
   extracted place names for context.
2. If the dateline is missing or unresolved, `extract_places(content)` runs
   a separate NER pass on the body. `georeference` uses the original title,
   body, dateline and extracted names for context. Only body occurrences
   count toward `body`, including repeats. Aliases at identical coordinates
   count together. The first body mention wins ties. Empty bodies and bodies
   without resolved locations proceed to step 3. The combined title and body
   georeferences remain unchanged for indexing and evaluation.
3. `places_centroid` looks up only the first Reuters PLACES label. This is
   the only step that reads those labels. [geocoder.py](src/extraction/geocoder.py)
   provides name normalization, aliases and a cached country table via its
   private `_load()` helper. GeoNames country points approximate centroids.
   Historical names such as Zaire and Burma use the corresponding country
   rows. A historical state without a matching row (e.g. USSR) stays unresolved.
4. Return `(None, None)` if no valid point exists. Zero coordinates are valid.

Run `python -m unittest -v tests.test_geopoint` from the repository root.
All seven controlled tests and four integration tests passed with the
2026-12-16 snapshot and `en_core_web_lg`. Tokyo won the body count even
when London dominated the combined mentions. Salvador resolved to Brazil (-12.97563, -38.49096)
despite the first label being `el-salvador`. The `usa` country row gave
(39.76, -98.5). Integration tests skip if the local gazetteer is absent.

## Rebuild the Reuters index (SCRUMIR-14)

Run from the repository root after the SCRUMIR-7 setup. Use the original
22 `reut2-000.sgm` through `reut2-021.sgm` files in `data/raw/reuters-21578/`,
the installed spaCy model and the team's matching `data/cache/gazetteer.tsv`
and `gazetteer_info.json` (SCRUMIR-10). Use the SCRUMIR-11 MiniLM cache in
`data/cache/models/`. To populate it once on a new machine with internet access,
run `python -c "from src.extraction.embeddings import embed_articles; embed_articles([dict(title='News', content='')])"`
before enabling offline mode.

**The rebuild deletes and recreates the local `reuters21578` index.** Stop
other writers first. Readers may see partial results until verification finishes.
The command checks the local Docker service, corpus IDs and dates, mapping
file, gazetteer checksum and model loading before replacement. It refuses
aliases, other names and endpoints outside `http://127.0.0.1:9200`.

```powershell
.\.venv\Scripts\Activate.ps1
docker compose up -d
python -m tests.elasticsearch_smoke
$env:HF_HUB_OFFLINE = "1"
$env:OMP_NUM_THREADS = "4"
$env:OPENBLAS_NUM_THREADS = "1"
python -m src.indexing.indexer --rebuild
Invoke-RestMethod http://127.0.0.1:9200/reuters21578/_count
Invoke-RestMethod http://127.0.0.1:9200/_cluster/health/reuters21578
```

[build_index(raw_dir, index_name)](src/indexing/indexer.py) checks the corpus
in one parser pass, then streams it again in batches of 1,000 (allowed range
500–2,000 plus a final remainder). It combines `parse_reuters`,
`extract_article_temporal`, `extract_georeferences`, `select_geopoint` and
`embed_articles`. Geographic extraction receives only title, content and
dateline. The geopoint selector alone can use PLACES for its third fallback.
Missing vectors are omitted. Each bulk action uses the original string ID
as Elasticsearch `_id`. After refresh, the unique IDs, successful writes and
`_count` must each reach 21,578 with no failed items. Use `_count` for articles
because low-level Lucene document counts can include nested records.

Inspect the ignored `data/processed/indexing/failures.jsonl` for item IDs,
statuses and reasons. A completed pass writes `summary.json` beside it.
An interrupted run can leave an incomplete index and an older summary.
Check the exit code and live count. Fix the cause and rerun the full command.
Save any logs you need before rerunning.

Run `python -m unittest -v tests.test_indexer` with the same prerequisites.
The live test rebuilds three real articles twice in a unique temporary index,
checks an unrelated control document and exercises a mapping rejection.
It removes only its own test indices.

The [full rebuild evidence](docs/indexing-results.md) records 21,578 unique
articles in 22 batches, zero failures, a green index and a verified count
of 21,578 in 19 minutes 14.37 seconds. Of these, 19,648 had geopoints and
21,577 had vectors. MiniLM truncated 3,933 inputs. Runtime varies by machine.

## Lexical and semantic retrieval (SCRUMIR-17)

With Elasticsearch running and `reuters21578` rebuilt, call the shared search
function from the repository root:

```python
from src.retrieval.ranking import search

print(search({"text": "cocoa harvest"}, "A", 10))
print(search({"text": "cocoa harvest"}, "B", 10))
```

Variant A retrieves up to 500 BM25 matches using `title^3` and `content^1`.
Variant B independently retrieves up to 500 vector neighbors using the same
pinned MiniLM model as the indexer and unions both streams by document ID.
It rescores the union with the lexical query so even semantic-only candidates
receive their actual BM25 score (zero for nonmatches). Cosine similarity is
calculated on the stored vectors of all candidates, with zero for missing
vectors. B combines min-max normalized BM25 and `(cosine + 1) / 2` with the
frozen weights `0.30 / 0.60` and `0.30 / 0.60`. A uses normalized
BM25 alone. The final sort uses score descending, date descending and numeric
ID ascending. `total` counts the candidate union before applying `limit`.
Approximate kNN may miss some exact nearest neighbors; its returned candidate
cap remains 500. See the [Elasticsearch 8.19 kNN documentation](https://www.elastic.co/guide/en/elasticsearch/reference/8.19/knn-search.html).

Both variants normalize the query with SCRUMIR-16 and preserve its warnings.
Time and place do not influence their candidates or scores. Q5 and other
text-free queries return an empty result list and a warning without embedding
or accessing Elasticsearch. Backend errors propagate to the caller for the
future API layer to handle. The next section describes variants C/D.

```powershell
python -m unittest -v tests.test_retrieval
$env:IR_TEST_REAL_EMBEDDINGS = "1"
python -m unittest -v tests.test_retrieval
# With local Elasticsearch 8.19.26 running:
$env:IR_TEST_REAL_RETRIEVAL = "1"
python -m unittest -v tests.test_retrieval
```

The live test uses the project mapping and real MiniLM vectors in its own
temporary index. It checks title boosting and independent candidate streams,
then removes its temporary index.

## Temporal and spatial ranking (SCRUMIR-18)

Variant C uses BM25, temporal and spatial signals. Variant D also uses semantic
similarity. Each active signal independently supplies up to 500 documents from
the full index. Temporal candidates are sorted by calendar-day distance to the
inclusive query range, using a Painless sort on publication `date`. Spatial
candidates are sorted by Elasticsearch arc distance on `geopoint` in kilometers.
Both streams exclude documents missing their respective field. Neither imposes
a date or distance cutoff. The candidate union is deduplicated by `_id`, with
at most 1,500 candidates for C and 2,000 for D. All active signals score that
union, including documents retrieved by a different stream. See the
[Elasticsearch 8.19 sort documentation](https://www.elastic.co/guide/en/elasticsearch/reference/8.19/sort-search-results.html).

For a temporal distance `d` in days or a spatial distance `d` in kilometers,
the Gaussian score is `exp(-0.5 * (d / scale)**2)`. Publication times are reduced
to their calendar day (the source has no timezone); a day inside the range is
distance zero and outside the range the nearest endpoint determines distance.
Spatial ranking uses the Haversine formula with Earth radius 6,371.0088 km.
Missing or invalid article dates/geopoints score zero, without removing the
corresponding active query weight. The frozen decay scales 7 days and 500 km yield
approximately 0.60653 at one scale and 0.13534 at two scales. Missing or
unresolved query components remove their signals and redistribute the remaining
weights. The whole candidate union is scored before applying the result limit.

The frozen weights are BM25 0.30, semantic 0.30, temporal 0.20 and spatial
0.20. C/D can answer a time-only or place-only query and text-free Q5. A/B retain
their previous text-free behavior. Unresolved components preserve SCRUMIR-16
warnings; a variant with no usable signal returns empty results.

### Training and freezing ranking parameters

**Status:** D19 frozen after the approved 21 December reassessment.
Mean T1–T4 training nDCG@10 is 0.610925, compared with D27 at 0.582034
and experimental D01 at 0.532965 on the same revised labels.
The 210 labels contain 144 grade-0, 62 grade-1 and 4 grade-2 judgments.
There are 53 current Baraa decisions based on Arabic summaries and
157 AI-origin judgments, including 12 proposals approved as a batch.
Independent human review and full-English-article human verification
remain pending. The earlier D27 experiment (0.600149 on its original
labels) is preserved. The active `evaluation/tuning_record.json` records
the measured training-only selection and provenance. Final effectiveness
metrics await Ali's human judgments.

Baraa owns training relevance evaluation and parameter selection. The preserved T1–T4 run at
`data/processed/retrieval_training/scrumir25audit/` contains 210 pairs with
a full `judgments.csv` master and `Baraa-all.csv` assignment. Use the existing
run if its recorded provenance matches the team's index and gazetteer.
The adopted reassessment is in `data/processed/retrieval_training/scrumir25reassessment/`.
Its `Baraa-final.csv`, `Baraa-training-methodology.json` and `scores.json`
preserve the revised labels, provenance and all 36 grid scores, using
the original pool and rankings. Its `previous_frozen_tuning_record.json`
preserves the previous selection. Follow the [judgment workflow](evaluation/judgments/README.md) for
review and reproducibility. If a new training run is needed,
`python -m evaluation.training_tuning prepare --run <new_run>` exports the
entire assignment for Baraa in a new directory. The previous `Ali-all.csv`
and older assignments are retained as historical records.

Use this reproducible grid procedure before judging evaluation queries:

1. Use the four fixed tuples T1–T4 in `evaluation/training_queries.json`.
   They include text, time and place examples and a text-free example, and
   are disjoint from the 15 evaluation tuples. Save the separate grade-0/1/2
   training judgments with article IDs.
2. In `src/retrieval/ranking.py`, enumerate weight tuples in BM25, semantic,
   temporal, spatial order: `(0.40, 0.30, 0.15, 0.15)`,
   `(0.50, 0.20, 0.15, 0.15)`, `(0.30, 0.30, 0.20, 0.20)`,
   `(0.40, 0.20, 0.20, 0.20)`. For each, try temporal scales `7, 3, 14`
   days and spatial scales `500, 250, 1000` km, in that order.
   Set `WEIGHTS`, `TEMPORAL_SCALE`, and `SPATIAL_SCALE` for each experimental
   run. The candidate streams stay fixed, so they can be collected once per
   training tuple with `collect_candidates` and reranked with `rank_candidates`.
3. Pool/deduplicate the top 20 training results for every D configuration,
   and the baseline A/B/C results. Judge the complete pool before comparing
   configurations. Compute mean training nDCG@10 using the AGENTS.md graded
   gain, discount and zero-for-unjudged rules. Select the configuration with
   highest mean nDCG@10, breaking exact ties by the first grid entry.
4. Record the training tuples, judgments, pool sizes, all grid scores, selected
   parameters, index snapshot and commit. Review the selection, set the three
   constants to those values and freeze them in the repository before Ali
   judges the freshly generated pool for the 15 evaluation queries.
   A/B/C renormalize the same selected weights
   on their permitted active signals. Evaluation judgments must never be used
   to choose parameters.
   Complete `evaluation/tuning_record.example.json` as a new tuning record
   using the actual selected parameters and measured training mean nDCG@10.
   The SCRUMIR-23 harness checks that this record matches the current ranking
   parameters and training tuples before exporting a manual judgment template.

### Reproduce Q1–Q5 and compare rankings

With the rebuilt `reuters21578` index and GeoNames/MiniLM caches available, run
from the repository root in Python. This prints actual top-10 IDs, titles,
scores and warnings for every variant. Compare A with C and B with D on the
same tuple, inspecting the publication date and geopoint of changed ranks.

```python
from src.retrieval.ranking import search

queries = [
    {"text": "cocoa harvest", "time": "February 1987", "place": "Brazil"},
    {"text": "oil prices OPEC", "time": "last week of March 1987", "place": "Persian Gulf"},
    {"text": "interest rates", "place": "Tokyo"},
    {"text": "grain exports", "time": "April 1987"},
    {"time": "15 June 1987", "place": "London"},
]
for number, query in enumerate(queries, 1):
    for variant in "ABCD":
        print(f"Q{number} / {variant}", search(query, variant, 10))
```

Run the focused tests with
`python -m unittest -v tests.test_hybrid_ranking tests.test_retrieval`.
The synthetic C test demonstrates a ranking change:
an article with raw BM25 9 and perfect time/place scores outranks one with
BM25 10 but a distant date/location. This is a test fixture, not a Reuters
retrieval result. To enable real Elasticsearch integration checks, set
`IR_TEST_REAL_RETRIEVAL=1` (PowerShell: `$env:IR_TEST_REAL_RETRIEVAL = "1"`).
The live hybrid test creates and deletes only its own temporary index, checks
both distance sorts, and compares A and C/D rankings. The real analyzer test
resolves Q1–Q5 against GeoNames and uses mocked Elasticsearch responses.

## REST API (SCRUMIR-20)

Install the pinned `requirements.txt` in Python 3.11, copy `.env.example` to
`.env`, and follow the Elasticsearch, GeoNames, MiniLM and index rebuild steps
above. The backend uses `ELASTICSEARCH_URL=http://127.0.0.1:9200` from `.env`
or the environment. From the repository root, start FastAPI:

```powershell
python -m uvicorn src.api.main:app --host 127.0.0.1 --port 8000
```

Open [Swagger UI](http://127.0.0.1:8000/docs) for the request and response
schemas or fetch `/openapi.json`. FastAPI serves the SCRUMIR-21 page in
`frontend/` at `/`. API routes and docs take precedence.

| Method and route | Request | Successful response |
| --- | --- | --- |
| `GET /autocomplete?q=coc` | Required string `q` (empty or fewer than 3 characters returns no suggestions) | `{"suggestions":["BAHIA COCOA REVIEW"],"warnings":[]}` |
| `POST /search` | Optional `text`, `time`, `place`, `variant` (A–D, default D), `limit` (integer 1–100, default 10), `reference_date` (ISO date, default 1987-10-20) | `{"total":1,"results":[{"id":"1","title":"BAHIA COCOA REVIEW","date":"1987-02-26T15:01:01","snippet":"Showers...","score":0.8,"geopoint":{"lat":-12.9777,"lon":-38.5016}}],"warnings":[]}` |
| `POST /georeferences` | Optional `text`, `time`, `place`, or `{}` | `{"places":[{"name":"Bahia","count":1,"location":{"lat":-12.29,"lon":-41.70}}],"warnings":[]}` |
| `POST /timeline` | Optional `text`, `time`, `place`, or `{}` | `{"buckets":[{"date":"1987-02-26","count":1},{"date":"1987-02-27","count":0}],"warnings":[]}` |

The example responses are illustrative fixtures. Timeline responses contain
daily buckets for the full collection interval, including zero-count days.
The `total` search field counts the candidate union before the result limit.

Example PowerShell requests (run while the server is running):

```powershell
$base = 'http://127.0.0.1:8000'
Invoke-RestMethod "$base/autocomplete?q=cocao"
Invoke-RestMethod "$base/search" -Method Post -ContentType 'application/json' -Body '{"text":"cocoa harvest","time":"February 1987","place":"Brazil","variant":"D","limit":10}'
Invoke-RestMethod "$base/search" -Method Post -ContentType 'application/json' -Body '{"time":"15 June 1987","place":"London","variant":"C"}'
Invoke-RestMethod "$base/georeferences" -Method Post -ContentType 'application/json' -Body '{"place":"Brazil"}'
Invoke-RestMethod "$base/timeline" -Method Post -ContentType 'application/json' -Body '{}'
```

The API uses the shared query analyzer and ranking service. An omitted query
component is empty. Search rejects a query with no usable signal across all
variants, even if the request is syntactically valid. A/B return HTTP 200 with
empty results and a warning for Q5, while C/D rank by time/place. Analytics
accepts `{}` or all blank components for the whole index. A request containing
only failed filters returns 422, while partially resolved queries keep their
warnings and remaining usable signals. No search logic or analytics aggregation
is duplicated in FastAPI.

Malformed inputs (including unexpected fields, `null` query strings, invalid
dates, variants or limits) return HTTP 422 with the same JSON error format as
an unusable query. For example, `POST /search` with `{"time":"soon"}` returns:

```json
{"error":"No usable text, time or place component","warnings":["Unresolved time: soon"]}
```

Unreachable Elasticsearch, a missing required index or an unavailable backend
returns HTTP 503. Warnings already produced by the query analyzer remain in
the response. Internal exception details stay in the server log.

```json
{"error":"Required backend is unavailable","warnings":[]}
```

**SCRUMIR-19 integration:** both analytics modules are merged into `main`.
The API calls `top_georeferences_with_warnings(query)` and
`daily_counts_with_warnings(query)` directly with the raw validated tuple.
Those functions normalize the query once, build the parent-document filters,
and return the complete response dictionary with warnings. If no supplied
filter can be resolved, the API translates `UnresolvedFilters` to HTTP 422
and preserves its warnings. Backend failures still return HTTP 503 with
any warnings already produced. The existing list-returning Python interfaces
remain available for other callers. See [Ali's analytics evidence](docs/analytics-results.md)
for the measured results against the full Reuters index.

Run the Python 3.11 API tests with the pinned requirements, including HTTPX
0.28.1 and HTTPCore 1.0.9 required by
[FastAPI TestClient](https://fastapi.tiangolo.com/tutorial/testing/):

```powershell
python -m unittest -v tests.test_api
```

These tests exercise FastAPI validation, the real analyzer, ranking and
analytics code with mocked Elasticsearch responses, all Q1–Q5 variant
combinations and analytics filters, and warning/error propagation. With the
full index and models available, run the opt-in tests against the actual
Elasticsearch service:

```powershell
$env:IR_TEST_REAL_API = '1'
python -m unittest -v tests.test_api.LiveApiTests
```

The tests are read-only on `reuters21578`.

Follow-up integration checks used Python 3.11.15 and the pinned 74-package
stack. The focused command passed 47 tests with five opt-in skips:

```powershell
python -m unittest tests.test_api tests.test_analytics.FilterTests tests.test_hybrid_ranking tests.test_retrieval -v
```

The analytics routes were exercised through the actual SCRUMIR-19 filter and
response-building functions, with Elasticsearch responses mocked. The full
suite with real MiniLM enabled ran 169 tests, with zero assertion failures,
19 Elasticsearch connection errors in existing live checks, and four opt-in
live-test skips. A real
Uvicorn loopback smoke test returned HTTP 200 for OpenAPI, short autocomplete
and Q5/A, HTTP 422 for unresolved-only analytics queries, and HTTP 503 with
preserved warning information for offline Elasticsearch. Elasticsearch was
offline locally, so a live API run against the full Reuters index remains to
be verified.

## Extraction evaluation (SCRUMIR-22)

Run from the repository root. Files are written to `evaluation/extraction/`.

```bash
python -m evaluation.extraction_eval places-predict  # sample and freeze predictions
python -m evaluation.extraction_eval places-score    # compare them with PLACES
python -m evaluation.extraction_eval time-sheet      # blank annotation sheet (already created)
python -m evaluation.extraction_eval time-score      # score the extractor on the annotations
```

### Countries against Reuters PLACES

- **Sample:** 500 articles drawn with seed 42 from the 18,798 that have PLACES
  labels.
- **Freezing:** `places-predict` removes PLACES from each article before
  extracting. It writes `place_predictions.jsonl` with the sampled IDs and
  countries. It refuses to overwrite that file without `--force`.
- **Scoring:** `places-score` is the only step that reads PLACES. Predicted
  country names are mapped to Reuters codes (`united states` → `usa`, with the
  others in `TO_REUTERS`). Continents and seas have no country and are left out.
  The representative-geopoint fallback is never a prediction.
- **Primary setting:** title and body georeferences plus the dateline country.
  Text only is reported as well.
- **Empty sets:** every sampled article has gold labels. An article with no
  prediction adds its labels as misses. Micro scores count (article, country)
  pairs. Macro scores average every country in the gold or the predictions; a
  country never predicted has precision 0, and one never in the gold has recall 0.

| Setting | Micro P | Micro R | Micro F1 | Macro P | Macro R | Macro F1 |
| --- | --- | --- | --- | --- | --- | --- |
| Text + dateline | 0.816 | 0.967 | 0.885 | 0.627 | 0.763 | 0.673 |
| Text only | 0.704 | 0.504 | 0.588 | 0.591 | 0.648 | 0.597 |

Result counts: 579 correct countries, 131 false positives and 20 misses. 95 of
the 500 articles have at least one error, and 8 have no prediction. Details are
in `place_results.json` and `place_errors.jsonl`.

What the errors show:

- **Most false positives are real mentions that Reuters did not label.**
  PLACES lists what an article is about, while the extractor finds every
  country mentioned. The top sources are "U.S." in passing (15), London as a
  market (9) and bonds "listed in Luxembourg" (8). Precision is therefore a
  lower bound for finding mentions.
- **The dateline adds most of the recall.** Many US articles never name the
  country in the text (recall 0.50 without the dateline).
- **Geocoder errors:**
  - Abbreviation not recognised: `READING, Penn.` → Reading, England, because
    `Penn.` is not in the abbreviation table.
  - Malformed source text: `ME}LBOURNE` was geocoded to the United States.
  - Not 1987 names: "North Yemen" became today's `yemen`, which matches neither
    of Reuters' two Yemens.
  - Company names read as places: "Maya" became the Philippines and "Piedmont"
    became Italy.
- These errors were found on the test sample. They are recorded here but not
  fixed, so the scores are not tuned on the evaluation data.

### Time expressions against manual annotations

`temporal_articles.md` holds 50 articles drawn with seed 43 from all articles
that have a title or body, plus the handout article (NEWID 1), which is
scored separately. Basel annotates them in `temporal_annotations.json`. Annotate
**blind**: don't run the extractor or look at its output before you finish.
For each article, set `annotator` to your name, list the expressions and set
`reviewed` to `true`.

**Easiest way:** open `evaluation/extraction/temporal_annotator.html` in a browser
by double-clicking it, keeping `temporal_annotator_data.js` in the same folder.
It works offline and never shows the extractor's output.
1. Type your name.
2. Select an expression in the article with the mouse and press **Add selection**.
3. Pick the start and end dates, or use the quick fills (Day, Month, Year, 7 days
   ending on a date). The value is filled for you.
4. Tick **Done** for each article, including articles with no expressions.

Work is saved in the browser as you go. **Download** gives a
`temporal_annotations.json`. Save regular downloads in a separate backup location.
Basel should preserve the original first-pass
download, resolve uncertain cases with Ali and save the completed reviewed
copy in `evaluation/extraction/`. **Load or merge** can restore a saved
download or identify conflicting entries. Keep both original copies when
conflicts are reported and resolve them manually. Confirm 51 of 51 reviewed
before scoring, including articles with no expressions and the handout article.
`time-tool` rewrites the page's
article data, `temporal_annotator_data.js`.

You can also edit the JSON by hand in this format:

```json
{"text": "the week ended February 22", "value": "1987-02-16", "start": "1987-02-16", "end": "1987-02-22"}
```

**What to annotate:** every expression that names a calendar date or period
you can place using the publication date, in the title or body.
- Examples: "February 22", "last year", "early January", "the first quarter",
  "1986/87", "Tuesday", "next week".
- Don't annotate vague times ("recently", "in recent years"), durations ("for
  three years"), clock times or ages.
- Copy `text` exactly as it appears in the article, including words that are
  part of the expression ("the week ended", "early", "last week of").

**Normalising:** `value` is `YYYY`, `YYYY-MM` or `YYYY-MM-DD` at the
expression's precision. For other ranges, use the start date. `start` and `end`
are inclusive days. Use the conventions at the top of
`src/extraction/temporal.py`:
- Weeks run Monday to Sunday.
- "The week ended D" is the 7 days ending on D.
- Early, mid and late month are days 1–10, 11–20 and 21–end.
- A date with no year takes the nearest year to the publication date.
- Fiscal years count as calendar years.

**Manual ownership:** Basel annotates the 50 articles and the separate
handout check. Ali reviews ambiguous dates and disagreements. Preserve
the first pass and agreed annotations with article IDs and review notes.

`time-score` first checks the file. Every article must be reviewed, every text
must appear in its article, and every date must be valid. It then reports:
- **Detection:** precision, recall and F1. Strict means the same text; lenient
  means one text contains the other.
- **Normalisation:** accuracy of the start and end bounds, and of the value, on
  matched expressions.
- **Correct:** a matched expression with the right bounds.

The scores go to `temporal_results.json`, and every miss, spurious expression
and wrong normalisation goes to `temporal_errors.json`.

## Retrieval evaluation (SCRUMIR-23)

The harness in `evaluation/retrieval_eval.py` compares A, B, C and D without
the frontend or HTTP API. It calls the existing `ranking.search` function
independently for each variant and saves the actual ordered results. Metric
formulas are in `evaluation/retrieval_metrics.py`.

### Query sets and prerequisites

[`evaluation/queries.json`](evaluation/queries.json) fixes 15 held-out tuples
with IDs Q1–Q15. Basel reviews these existing tuples before final pooling.
Q1–Q5 reproduce the handout exactly. Q6/Q15 cover all three
signals, Q7/Q12 use text and place, Q8/Q11 use text and time, Q9 has only time
and place, Q10 has only text, Q13 has only time, and Q14 has only place. The
extra topics and dates were fixed before running retrieval or observing any
variant's effectiveness. The four separate training tuples T1–T4 are in
[`evaluation/training_queries.json`](evaluation/training_queries.json).
The loader rejects duplicate IDs/tuples, changed mandatory examples, incorrect
evaluation-set sizes, and overlap between training and evaluation tuples.

Use the rebuilt 21,578-document `reuters21578` index on Elasticsearch 8.19.26,
the pinned Python environment, and the shared GeoNames and MiniLM caches.
Keep the index stable during a run. The harness checks its UUID and count
before and after retrieval. The selected ranking weights and decay scales
must be trained only on T1–T4 (or a separately documented replacement training
set), as described in [SCRUMIR-18](#training-and-freezing-ranking-parameters).

The approved AI-assisted training grid has been scored. The measured
[`evaluation/tuning_record.json`](evaluation/tuning_record.json) contains the
exact training tuples, selected weights and scales, measured mean nDCG@10,
methodology and evidence fingerprints. The matching parameters are frozen in
`src/retrieval/ranking.py`. The harness verifies the training tuples and
parameters against this record. Final human labels and metrics are pending.

### Generate the shared judgment pool

The current frozen final run was generated in `data/processed/retrieval_eval/run02`
with 509 pairs. Ali's complete blank assignment is in `assignments/Ali.csv`.
The earlier 507-pair D27 run (`run01`) is retained as historical evidence.
For a genuinely new frozen run, choose an unused output directory. The
command below records how the current run was generated:

```powershell
python -m evaluation.retrieval_eval pool --run-dir data/processed/retrieval_eval/run02 --tuning-record evaluation/tuning_record.json
```

The command makes 60 independent search calls (15 queries × four variants)
with `limit=100`. It saves the complete available top 100 ranks and warnings in
`rankings.json`, along with the query sets, actual weights, scales, candidate
size, model revision, reference date, GeoNames information, Git revision and
index identity. For each query, `pool.json` unions only the first 20 results of
each ranking by string Reuters article ID, recording the original variant/rank
in `retrieved_by`. Duplicate IDs within a ranking are rejected since the
retrieval contract requires unique ranked articles. Candidate streams never
cross variants. A/B must return empty lists for Q5.

`judgments.csv` contains one blank row per query/article pair with the raw
query, article ID, title, publication date, dateline and full source text.
The CSV is sorted by query and numeric ID and hides variant provenance and
scores from judges. A content fingerprint (`run_id`) binds every row to the
saved rankings. The output directory is created only after successful retrieval
and preparation; existing runs are protected from accidental overwrite.
Generated rankings, pools and reports live under ignored `data/processed/`.

For development only, the same `pool` command without `--tuning-record` makes
an experimental preview under the specified directory. It exports rankings
and a pool but no judgment CSV. Do not use preview results to choose weights,
scales or evaluation queries. Regenerate in a new directory after tuning.

### Annotate, import and compute the report

The current `run02/assignments/Ali.csv` contains Ali's complete blank
assignment. It was created by running
`python -m evaluation.distribute_judgments --run-dir data/processed/retrieval_eval/run02`.
Open it as UTF-8 in a CSV editor, preserving the query ID, article ID and run ID.
Ali judges every pair against all supplied components, using the full article
and dateline:

- `0`: irrelevant.
- `1`: partly relevant to the query.
- `2`: fully relevant to the query.

Leave a cell blank until a person has reviewed that article for that query.
Record annotator, reviewer and notes. Baraa reviews flagged cases and a
representative spot check, with disagreements adjudicated before scoring.
Keep Ali's first pass and use a separate final CSV. One label per query/article
pair applies to all variants. See the [judgment workflow](evaluation/judgments/README.md).
The header-only
[`evaluation/judgments/template.csv`](evaluation/judgments/template.csv)
documents the reusable format. Final minimal label files can retain `run_id`,
`query_id`, `article_id`, `grade`, and optional annotation/review fields.

After completing Ali's adjudicated final CSV, run:

```powershell
python -m evaluation.retrieval_eval score --run-dir data/processed/retrieval_eval/run02 --judgments data/processed/retrieval_eval/run02/final/Ali.csv
```

Without `--judgments`, the command reads the generated `judgments.csv` in the
run directory. It verifies the run fingerprint, exact shared pool, grade
values and unique query/article keys across all files. Missing or blank pool
judgments, unexpected IDs, duplicates and mismatched runs cause scoring to fail
without writing a final report. **Explicit grade 0 is a completed judgment.**
Only unjudged results outside the judged pool count as grade 0 for metric
calculation. The scorer uses the saved rankings, so it does not contact
Elasticsearch, rerank articles or change parameters after judging.

### Metric rules and interpretation

| Metric | Calculation |
| --- | --- |
| Precision@10 | Number of grade 1/2 hits in ranks 1–10 divided by 10, including missing ranks as zero. |
| AP@100 | Sum precision at each relevant rank up to 100, divided by the total grade 1/2 articles in the judged query pool. Zero if that pool has no relevant article. |
| MAP@100 | Mean AP@100 over all 15 queries, including queries/variants with empty result lists. |
| nDCG@10 | Sum graded gains `2**grade - 1` discounted by `log2(rank + 1)`, divided by ideal DCG from the highest grades in the same judged pool. Zero when ideal DCG is zero. |

A successful score run prints a comparison table and writes `report.json`
containing per-query and aggregate metrics, D-minus-A metric differences,
Q1–Q5 top-10 results, pool sizes, relevant counts, unjudged-at-100 counts,
warnings, frozen parameters and a judgment fingerprint. The AP denominator
counts relevant documents in the entire judged pool, including those a variant
did not retrieve; the nDCG ideal uses the same pool. Higher metrics are better.
These measurements are pool-dependent, since documents below the pooled ranks
may be relevant but unjudged. Use the per-query comparison and saved result
lists for SCRUMIR-24's ranking-change and three failed-query analyses. No
measured scores or genuine judgments are included in this implementation.

Run the focused evaluation tests:

```powershell
python -m unittest -v tests.test_retrieval_eval
# When the actual index and model caches are available:
$env:IR_TEST_REAL_EVAL = '1'
python -m unittest -v tests.test_retrieval_eval.LiveEvaluationTests
```

The tests include hand-calculated binary and graded metric examples and a
synthetic complete evaluation with temporary files. The live retrieval check
uses the real index for Q1/Q5 without creating relevance labels.

Implementation checks passed 18 focused tests, with the live retrieval test
skipped. The full suite with real MiniLM enabled ran 188 tests, with zero
assertion failures, 19 existing Elasticsearch connection errors and five
live-test skips. The real query analyzer resolved all 15 evaluation and four
training tuples. The actual pool command failed cleanly against the offline
Elasticsearch service without creating a partial run directory. Human training
and evaluation labels and final measured metrics remain pending.

## Title autocomplete (SCRUMIR-15)

Call `autocomplete(prefix: str) -> list[str]` from
[src/retrieval/autocomplete.py](src/retrieval/autocomplete.py). The function
trims the input and returns `[]` below three characters without opening a
client. Otherwise it uses `ELASTICSEARCH_URL` to search the existing
`reuters21578` index and closes the client after the call.

A `match` query on `title.autocomplete` requires all words (`operator: and`)
in any order. The standard search analyzer lowercases the input. The indexed
edge n-grams match prefixes of 3–15 characters anywhere in the title.
If the first search finds no suggestions, a second match uses
`fuzziness: AUTO`, `prefix_length: 1` and adjacent transpositions. This
allows the last two letters in `cocao` to swap. On the full index, fuzzy
matching alone expanded `coc` from 96 to 4,616 matching documents before
deduplication. Trying exact prefixes first kept the top result relevant.

Elasticsearch ranks by descending score, breaks ties by ascending
`title.keyword` and collapses identical titles on that keyword before
returning up to ten. Suggestions preserve the original source text.
Short words have no exact prefix token, and words over 15 characters
have no complete token in this field. Fuzzy matching compares prefixes,
requires the first character to match and can miss typos that already
match another prefix. It never fills unused exact slots with fuzzy results.

### Run the checks

With the environment active and the populated index available, run

```powershell
python -m unittest -v tests.test_autocomplete
python -c "from src.retrieval.autocomplete import autocomplete; [print(q, len(t), t) for q in ('co','coc','cocoa','cocao','opec oil') for t in [autocomplete(q)]]"
```

### Observed suggestions on 21,578 Reuters articles

`co` returned `[]` (0). The complete ordered results for the other four
inputs are below. `cocoa` and `cocao` returned the same ten titles.

| Rank | `coc` (10) | `cocoa` and `cocao` (10 each) | `opec oil` (9) |
| ---: | --- | --- | --- |
| 1 | `BAHIA COCOA REVIEW` | `BAHIA COCOA REVIEW` | `IRAQ REJECTS NEW OPEC OIL QUOTA` |
| 2 | `BAHIA COCOA FUTURES CLSG` | `BAHIA COCOA FUTURES CLSG` | `INTERNATIONAL SPOT OIL PRICES FIRM ON OPEC ACCORD` |
| 3 | `COCA-COLA <KO> EXECUTIVE RESIGNS` | `COCOA BUFFER DIFFERENTIALS DETAILED` | `OPEC PRESIDENT SAYS OIL MARKET BEING MANIPULATED` |
| 4 | `COCOA BUFFER DIFFERENTIALS DETAILED` | `EC COMMISSIONER WELCOMES COCOA ACCORD` | `OPEC WANTS 18 DLR OIL PRICE - OAPEC OFFICIAL` |
| 5 | `EC COMMISSIONER WELCOMES COCOA ACCORD` | `GHANA COCOA PURCHASES SLOW` | `U.S. OIL PRICES STRONG AHEAD OF OPEC MEETING` |
| 6 | `GHANA COCOA PURCHASES SLOW` | `NY COCOA FUTURES CLOSE MIXED` | `DECLINE IN U.S. DOLLAR MAY BOOST OPEC OIL PRICE` |
| 7 | `NY COCOA FUTURES CLOSE MIXED` | `COCOA EXPORTERS EXPECTED TO LIMIT SALES` | `OIL MARKETS SHOW RESPECT FOR NEW OPEC ACCORD` |
| 8 | `COCA COLA <KO> SAYS RUMORS INCORRECT` | `COCOA WORKING GROUP MEETING DELAYED` | `SAUDI OIL MINISTER SEES NO NEED TO ALTER OPEC PACT` |
| 9 | `COCA-COLA <KO> IN FILM COLORING VENTURE` | `HAITI, CZECHOSLOVAKIA JOIN COCOA ORGANIZATION` | `SAUDI OIL MINISTER FORESEES NO NEED FOR NEW OPEC MEASURES BEFORE JUNE 25` |
| 10 | `COCOA EXPORTERS EXPECTED TO LIMIT SALES` | `JAPAN JOINING INTERNATIONAL COCOA AGREEMENT` | — |

For SCRUMIR-20, wrap the list in `{"suggestions": [...], "warnings": []}`
on `GET /autocomplete?q=...`. Search failures propagate to the API layer.
For SCRUMIR-21, render titles as plain text so Reuters tickers such as
`<KO>` remain visible.

## Map and timeline analytics (SCRUMIR-19)

Use the populated SCRUMIR-14 index and the local SCRUMIR-10 gazetteer.
From the repository root with the environment active, run
`python -m unittest -v tests.test_analytics`. All 15 focused tests passed.
The full suite passed 136 tests with the optional real MiniLM test enabled.
See [measured results and runnable demonstrations](docs/analytics-results.md)
for the top tens, query inputs, normalized country comparison and response fixtures.

- [top_georeferences(query)](src/analytics/georeferences.py) groups nested
  `georeferences.text` by exact surface name. A nested count includes repeated
  mentions. `reverse_nested` returns to articles so each counts once per name.
  Terms are ordered by that parent count descending, then name ascending,
  before taking ten. This was verified on one primary shard. With multiple
  shards, local candidate pruning can miss global winners. Recheck with
  exhaustive bucket enumeration before distributing this aggregation.
  The `geo_centroid` marker averages all matching mentions, so repetitions
  affect the marker and ambiguous names can plot between locations.
- `top_reuters_places()` separately counts parent documents by Reuters label.
  The leading extracted name was U.S. (3,309 articles). The editorial label
  usa occurred in 12,541. Extracted names include cities, aliases and regions.
  Grouping extracted countries once per article gave 6,009 for usa.
- [daily_counts(query)](src/analytics/timeline.py) uses a daily calendar
  histogram on publication `date`, with zero minimum count, extended bounds
  and an exclusive October 21 hard upper bound. All 237 days from February 26
  through October 20, 1987 remain visible even with no hits. The unfiltered
  sum was 21,578. April alone matched 5,661 articles.

[Shared filters](src/analytics/_filters.py) call `analyze_query` once per
request. A blank tuple, `{}` or `None` selects all articles. Text matches
any analyzed term in title or content using `multi_match`. Time includes
both publication days through 23:59:59 without timezone conversion.
Countries match the normalized country of any extracted mention, including
cities within the country. Cities and regions match the resolved coordinates
and country on one nested mention. The tiny coordinate box compensates for
storage rounding. The index lacks geographic IDs, so features sharing both
coordinates and country cannot be distinguished. Persian Gulf includes
explicit aliases such as Gulf, without inferring regional membership.
Q1, Q2 and Q5 matched 1, 6 and 2 articles respectively. All active components
must match the same parent article. Aggregations cover every match without
ranking or candidate limits. Unresolved components produce warnings and
are dropped only when another filter remains usable.

**API and UI handoff.** Baraa can call `top_georeferences_with_warnings`
and `daily_counts_with_warnings` directly for `POST /georeferences` and
`POST /timeline`. Catch `UnresolvedFilters` before `ValueError` for 422
and preserve `exc.warnings`. Map service unavailability to 503. Basel can
plot `places[].location` with name and count, chart all `buckets[]` by date
including zeros, and show warnings or errors beside the affected view.

## Search and analytics page (SCRUMIR-21)

[frontend/](frontend/) is a static HTML and JavaScript page with no libraries
or build step. FastAPI serves it at `/`, so start the API as in the REST API
section and open <http://127.0.0.1:8000/>. The page works without internet
access.

- **What, When, Where:** the query tuple. Each field is optional. Q1–Q5 buttons
  fill the handout examples and run them.
- **Autocomplete:** typing 3 or more characters in What calls
  `GET /autocomplete` and lists up to 10 titles. Arrow keys and Enter choose one.
- **Results:** `POST /search` with the chosen variant (A–D, default D), number
  of results (1–100) and optional reference date. Each result shows its rank,
  title, date, ID, score, location and snippet.
- **Top 10 places:** `POST /georeferences` drawn on a world map, with circle
  area proportional to article count, and as a table. Names sharing one point,
  such as `U.S.` and `United States`, share a circle. Orange dots mark the
  current results' geopoints.
- **Articles per day:** `POST /timeline` as a daily bar chart from 26 February
  to 20 October 1987, including zero days. Hover shows the count. "Show as
  table" lists every day.

The map and the timeline use the same text, time and place as the search,
or `{}` (the whole collection) on load and after Clear. Warnings appear above
the panel they concern. HTTP 422 and 503 errors show the API's `error` text
and warnings in that panel instead of results. Dates are displayed as the
source gives them, without timezone conversion.

**Mock mode:** open `frontend/index.html?mock` directly from disk, or
<http://127.0.0.1:8000/?mock>, to test the page without Elasticsearch.
[mock.js](frontend/mock.js) imitates the four routes, including the 422
and warning cases. [mock_data.js](frontend/mock_data.js) holds the real
whole-collection places and days from `tests/fixtures/analytics_*.json`
and a sample of corpus titles. Mock rankings and filtered counts are fake.

Run `python -m unittest -v tests.test_frontend`. It checks that the API serves
the page and its files, that the page calls exactly the four routes, that it
loads nothing from the internet, and that the mock data has the API shapes.

The land outline in [world_land.js](frontend/world_land.js) is Natural Earth
1:110m land (`ne_110m_land`), public domain, converted to an equirectangular
SVG path. Cite it in the report as "Made with Natural Earth".

## End-to-end integration and cross-review (SCRUMIR-25)

See [integration verification](docs/integration-review.md) for the independently
measured full rebuild, Q1–Q5 rankings, live tests, API and analytics checks, and
remaining delivery requirements. The [team walkthrough](docs/team-walkthrough.md)
contains the module reading order, demonstration questions and reciprocal
review checklists. Each teammate must complete their human review and participate
in the walkthrough before SCRUMIR-25 is finished.

For the lecturer's oral code discussion, use the
[code discussion guide](docs/code-discussion-guide.md) to study each module's
functions, callers, algorithms, design decisions and practice questions.
