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
scored separately. Annotate them in `temporal_annotations.json`. Annotate
**blind**: don't run the extractor or look at its output before you finish.
For each article, set `annotator` to your name, list the expressions and set
`reviewed` to `true`.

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

**Splitting the work:** split the 50 articles among the three of us. A second
person checks each set and settles disagreements.

`time-score` first checks the file. Every article must be reviewed, every text
must appear in its article, and every date must be valid. It then reports:
- **Detection:** precision, recall and F1. Strict means the same text; lenient
  means one text contains the other.
- **Normalisation:** accuracy of the start and end bounds, and of the value, on
  matched expressions.
- **Correct:** a matched expression with the right bounds.

The scores go to `temporal_results.json`, and every miss, spurious expression
and wrong normalisation goes to `temporal_errors.json`.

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
