# spatio-temporal-news-search
A smart spatio-temporal news retrieval system using Elasticsearch and NLP, combining keyword search, semantic similarity, temporal relevance, and geographic proximity to rank Reuters news articles, with interactive search, autocomplete, and data visualization.

## Source data

The Reuters-21578, Distribution 1.0 collection is in `data/raw/reuters-21578/`. Its 22 SGML files, `lewis.dtd`, and original `README.txt` are kept together. The collection's README describes research-use terms and the required acknowledgment for published results.

## Team setup

Use [AGENTS.md](AGENTS.md) as the single self-contained project contract. Each teammate can give it to an AI assistant along with their assigned Jira task. The original course handout is in `docs/Project/`.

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
