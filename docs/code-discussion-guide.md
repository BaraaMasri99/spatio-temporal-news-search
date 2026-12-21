# Code discussion guide

Study this alongside [AGENTS.md](../AGENTS.md), the [course handout](Project/IR-Project-Handout_Fall_2026-2027.docx.pdf), the [team walkthrough](team-walkthrough.md), and the [measured integration results](integration-review.md). The code below refers to the implementation as reviewed on the documentation branch. Each student should be able to follow both pipelines and explain the difficult expressions in their own words. SCRUMIR numbers identify the Jira tasks and the team ownership described in AGENTS.md.

## How to study the project

Start with the question the code answers, then trace one input to its output. Read the table for the module, open the named functions, and follow their callers. Finally explain the design choices and answer the practice questions from memory. Use actual measured evidence in the report and demo.

Two pipelines share the same Elasticsearch index:

- **Indexing:** 22 Reuters SGML files → parser → temporal expressions and geographic mentions → one representative geopoint and MiniLM vector → explicit Elasticsearch mapping → bulk writes → count verification.
- **Query:** browser → FastAPI request schema → shared query analyzer → independent permitted candidate streams → normalized relevance scores and ranking → JSON response → results/map. The analytics services use the same query analyzer with full-index filters and aggregations.
- **Evaluation:** freeze predictions or rankings before judging, then compare against the appropriate human or editorial labels. Tuning uses only the separate training tuples.

## SCRUMIR-6/7 — Contract, environment and configuration

**Purpose:** establish reproducible runtime and common document, query and response shapes so each student's module can work with the others.

**Inputs and outputs:** raw immutable SGML, pinned Python packages, local configuration, Compose configuration and cache files enter the pipeline. The resulting environment is a single Elasticsearch node at 127.0.0.1:9200, Python 3.11 and a FastAPI server. AGENTS.md defines the data passed between modules.

| Function | File | Purpose | Inputs | Outputs | Called by |
| --- | --- | --- | --- | --- | --- |
| main | tests/elasticsearch_smoke.py | Check local backend | ELASTICSEARCH_URL from env/.env | Exit code and health message | README verification command |
| _client | src/indexing/indexer.py | Create safe local indexing client | Environment URL | Elasticsearch client | build_index, isolated indexer tests |
| _check_server | src/indexing/indexer.py | Check version, cluster and node health | Client | Returns normally or raises | build_index, _recreate |

**Execution flow:** install the exact pinned dependencies once → prepare the GeoNames and MiniLM caches → start Compose → check Elasticsearch version/health → build the index explicitly → serve the existing application.

**Libraries:** Docker Compose defines the local Elasticsearch service and persistent volume; python-dotenv loads local environment variables; elasticsearch and elastic-transport send typed requests and propagate backend errors. The Python client and server are both major version 8, with server 8.19.26 pinned.

**Design decisions:**

- docker-compose.yml binds to loopback and disables authentication for local development; one primary node and a persisted esdata volume keep setup straightforward. The JVM heap is fixed at 1 GB in Compose.
- requirements.txt pins dependencies including the spaCy model. Reproducibility matters because model versions and Elasticsearch behavior can affect extraction and ranking.
- .env.example documents the local URL; .env, .venv and data/cache are ignored by Git. Generated results under data/processed can be rebuilt. Keep raw SGML and shared evaluation evidence.
- Python 3.11 and the particular versions are team-approved. Any broader deployment or architecture change requires agreement.

**Difficult references:** docker-compose.yml healthcheck, port binding and volume; AGENTS.md sections 2–3; requirements.txt exact version pins; tests/elasticsearch_smoke.py and indexer._check_server.

**Questions to practice:**

1. **Why one Elasticsearch index?** It supports lexical matching, vector search, dates, points and nested aggregations over the same documents.
2. **Why pin dependencies?** Teammates and the grader use compatible versions; NLP or indexing changes could change the evidence.
3. **Why a persistent volume?** The index survives service stop/restart, saving a costly full rebuild.
4. **Does healthy Elasticsearch prove the corpus is indexed?** No. Independently check the reuters21578 count and unique IDs.
5. **Why is the indexer restricted to the local URL?** The rebuild has intentional deletion steps; local-target validation confines that risk.
6. **Why do we keep the source data?** Reproducibility, original editorial labels and the ability to re-annotate or rebuild from the reference collection.

## SCRUMIR-8 — Reuters parsing

**Purpose:** convert malformed Reuters-21578 Distribution 1.0 SGML into a consistent article dictionary.

**Inputs and outputs:** 22 latin-1 SGML files; each article yields string id, title, content, date and dateline, original places/topics lists and authors list. Missing text stays empty, missing author email stays None. Optional parser statistics collect counts. The standalone CLI writes articles.jsonl and parse_report.json.

| Function | File | Purpose | Inputs | Outputs | Called by |
| --- | --- | --- | --- | --- | --- |
| parse_reuters | src/parsing/reuters_parser.py | Iterate the corpus | Directory, optional stats dict | Iterator of article dicts | indexer, evaluation scripts, parser CLI |
| parse_article | same | Interpret one Reuters block | Opening attributes and body | (article, notes) | parse_reuters |
| _tag, _decode | same | Locate tolerant field and decode entities | Raw text, tag name | Raw field or None; cleaned string | parse_article, _parse_text, parse_date |
| _parse_text | same | Handle NORM, BRIEF and UNPROC | Inner TEXT, article type | title, dateline, content | parse_article |
| parse_date | same | Normalize source timestamp | Raw DATE, or None | ISO string and optional problem note | parse_article |
| parse_authors | same | Split genuine byline | Raw AUTHOR, or None | Author dictionaries | parse_article |
| new_stats, main | same | Count and export parsing | Corpus/output paths | Statistics and JSONL/report | parser CLI, indexer preflight |

**Execution flow:** sort files → read latin-1 → locate raw Reuters blocks with regex → locate raw fields → decode field entities and clean text → build article and validation notes → yield article and accumulate statistics.

**Libraries:** re handles malformed markup and wire-service patterns; html.unescape decodes entities; pathlib reads files in deterministic order; json writes structured evidence.

**Design decisions:** the parser uses tolerant regex rather than strict XML because source SGML lacks a valid uniform XML structure. Tag boundaries are located before entity decoding. Titles and datelines collapse whitespace; normal bodies reconstruct paragraphs, UNPROC retains lines, and BRIEF's placeholder is removed. The source time has no timezone and the parser does not add one. The recorded malformed timestamp on ID 17192 keeps the date with midnight and an explanatory note.

**Difficult references:** _ARTICLE_RE lookahead terminates on close tag, next article or EOF; _tag allows missing closing markup; _TEXT_TYPE_RE and _parse_text select content behavior; _DATE_RE extracts timestamp fields; parse_authors removes Reuters affiliation and creates email=None.

**Questions:**

1. **Why latin-1?** The handout specifies the collection encoding. Reading it as UTF-8 can reject source bytes.
2. **Why decode HTML after locating tags?** Decoded angle brackets in an article must remain text rather than being mistaken for markup.
3. **How do BRIEF and UNPROC survive indexing?** BRIEF may have a title only; UNPROC can have content without a title. Both still yield dictionaries with IDs.
4. **Why are id values strings?** The contract uses NEWID strings and Elasticsearch _id; numeric ordering is handled separately for ties.
5. **Why yield articles instead of accumulating all of them?** The indexer can process bounded batches, and evaluation can choose to materialize the collection when needed.
6. **How is malformed time handled?** Parse the date and use midnight for an impossible hour/minute/second, recording the reason; unparseable dates become empty and preflight rejects them.
7. **How do we know parsing worked?** The full-corpus tests and integration summary record 21,578 unique IDs, 22 files, missing fields and the handout article.

## SCRUMIR-9 — Temporal extraction and normalization

**Purpose:** detect time expressions in title/body and interpret them against the article date. Apply the same rule engine to a user query with the optional reference date.

**Inputs and outputs:** text and a reference date string; extract_temporal returns a list of {text, value, start, end} dictionaries. normalize_query_time returns inclusive start/end or None when unresolved. Query reference defaults to 1987-10-20.

| Function | File | Purpose | Inputs | Outputs | Called by |
| --- | --- | --- | --- | --- | --- |
| extract_article_temporal | src/extraction/temporal.py | Extract from title + body | Article dict | Expression list | indexer._documents, extraction evaluation |
| extract_temporal | same | Convert resolved spans | Text, publication date | Expression dictionaries | extract_article_temporal |
| normalize_query_time | same | Resolve query period | Text, optional reference date | Range or None | query_analyzer.analyze_query |
| _scan | same | Run rules and resolve overlaps | Text, reference date, query flag | Spans and invalid flag | both public extraction methods |
| _rx | same | Compile shared regex fragments | Pattern string | Compiled pattern | _RULES and prefix constants |
| _month_date, _day_first, _year | same | Resolve date/month/year matches | Context and regex match | Span or skip/invalid | _scan via _RULES |
| _period, _add_months, _pick_year | same | Calendar arithmetic/year resolution | Date, unit/count or span factory | Span/date | base rules |
| _extend, _ended, _part, _narrow | same | Apply compound expression prefixes | Span/context and match | Extended or narrowed span | _scan, _extend |
| _Span.as_dict | same | Preserve text and normalized precision | Resolved span and original text | Indexed expression dict | extract_temporal |

**Execution flow:** compile reusable patterns → scan all base rules → create _Span objects → attach preceding phrase rules → sort by earliest start and longest span → skip overlaps → serialize article expressions or combine query bounds.

**Libraries:** Python re for regex; datetime.date and timedelta for real day arithmetic; calendar.monthrange for valid month ends; frozen dataclasses _Span/_Context and dataclasses.replace for explicit immutable intermediate values.

**Design decisions:** _RULES maps patterns to functions instead of building a separate query normalizer. The same calendar policies handle article and query ranges, with query context allowing ambiguous lowercase month names. Weeks are Monday–Sunday, "week ended D" is the seven days ending D, last week of a month is its last seven days, and early/mid/late month are ten-day ranges with representative values on 5/15/25. _pick_year prefers nearby year possibilities with directional words and limited contextual bias. Explicit year expressions override the anchor. Impossible expressions reserve overlapping text so their fragments are not falsely resolved. Relative year and month precision are preserved for the mapping.

**Difficult references:**

- _BLOCKS and _rx expand named regex blocks and replace underscore markers with same-line whitespace. NOTQTY excludes units and quantities such as "1950 tonnes".
- _month_date distinguishes ambiguous month words and yearless expressions; _year rejects many numeric table cells.
- _pick_year generates possible spans in reference year ± 1, then chooses by direction or proximity.
- _extend repeatedly widens a span to incorporate prefixes; _ended uses end + one day minus the requested duration to find an inclusive start.
- _scan sorts by start, negative stop and invalid flag and tracks covered offsets so matches cannot overlap.
- _Span.as_dict uses the original text offsets, with year/month precision and start/end bounds.

**Questions:**

1. **Why use the article date?** "Last year" in 1987 means 1986. Today's date would invalidate historical normalization.
2. **What is the difference between value and start/end?** Value preserves the precision or representative date; bounds give searchable inclusive periods.
3. **How does the week ended February 22 in article 1 resolve?** The day rule finds Feb 22, then _ended expands to February 16–22, 1987.
4. **How is "last week of March 1987" handled?** The month rule resolves March, then _part selects the last seven days, March 25–31.
5. **Why a separate _Context with query mode?** Query time is intended as a time signal, while a lowercase "may" in body text is usually a verb.
6. **Why both _SKIP and _INVALID?** Non-date text may be ignored; an impossible date should prevent overlapping fragments from becoming valid dates.
7. **Why omit unresolved temporal input from ranking?** It contributes a warning and no active query weight. Inventing a date would change the requested intent.
8. **Why not claim perfect normalization?** The rules encode approximations and context heuristics. SCRUMIR-22 measures detection and correctness against manual annotations.

## SCRUMIR-10 — Geographic extraction (spaCy)

**Purpose:** find geographic surface names in title/body and resolve them with the local geocoder while preserving repeated mentions.

**Inputs and outputs:** an iterable of article dictionaries with title, content and dateline; extract_georeferences yields one list per article of {text, location: {lat, lon}, country}, omitting unresolved names. It does not use Reuters PLACES.

| Function | File | Purpose | Inputs | Outputs | Called by |
| --- | --- | --- | --- | --- | --- |
| _load_model | src/extraction/geographical.py | Lazy-load NER model | None | spaCy pipeline | extract_places_batch |
| _places, _clean | same | Filter/clean geographic entities | spaCy Doc/entity text | Place names | extract_places_batch |
| extract_places_batch | same | Batch NER | Iterable of texts, batch size | Ordered list per text | _with_places, evaluation.predict_places |
| extract_places | same | Single-text convenience | Text | Names | geopoint._body_mentions |
| dateline_city, geocode_dateline | same | Interpret source dateline | Dateline, contextual names | Name or resolved point/country | geopoint, evaluation, georeference |
| georeference | same | Resolve distinct names using context, restore repetitions | Article, names | Resolved mention list | extract_georeferences, evaluation, geopoint |
| extract_georeferences, _with_places | same | Preserve batch alignment | Article iterable, batch size | Per-article lists / article-name pairs | indexer._documents, diagnostic CLI |
| main | same | Produce whole-corpus extraction diagnostics | Processed parser directory | Georeferences JSONL and report | Module CLI |

**Execution flow:** concatenate title/body → batch spaCy NER → keep GPE/LOC/FAC → clean names → geocode distinct names with dateline and other text mentions → return resolved names in mention order.

**Libraries:** spaCy en_core_web_lg supplies trained NER; lru_cache keeps the pipeline loaded; itertools.islice limits per-batch work; Counter summarizes optional diagnostics.

**Design decisions:** preserve original headline case during NER, as the documented sample experiment found more places in the originals. Only then normalize certain extracted uppercase names. The dateline supplies context and a separate representative location, not an extra nested mention. Repeated mentions help demonstrate body frequency and require distinct-parent aggregation later. PLACES are removed from actual extraction inputs.

**Difficult references:** _places recognizes "U.S. Gulf" before a Gulf entity; georeference builds a context including deduplicated surface names; _with_places uses bounded batches and zip to align results. The indexer checks that alignment again.

**Questions:**

1. **Why GPE, LOC and FAC?** They identify political places, other locations and facilities as potential geographic mentions.
2. **Why use spaCy instead of listing every possible place in a regex?** The trained recognizer uses text context and identifies candidate entities before lookup.
3. **Why exclude tagger/parser/lemmatizer from loading?** The NER extraction only needs the relevant trained pipeline components.
4. **Why keep repeated mentions?** A place may appear several times; body frequency matters and analytics later explicitly counts distinct parent articles.
5. **Why resolve each distinct name only once per article?** Every repeat shares the same context, avoiding redundant geocoder calls while preserving its mention.
6. **Does the dateline's city become an extracted body georeference?** No. It guides disambiguation and is geocoded separately for geopoint selection.
7. **Why avoid Reuters PLACES?** They are reference labels for evaluation; feeding them to the extractor would leak evaluation information.

## SCRUMIR-10 — Offline GeoNames geocoder

**Purpose:** turn candidate names into coordinates and historical country labels using an offline gazetteer and article/query context.

**Inputs and outputs:** surface name and optional context dictionary (dateline, places, text, allow_small). geocode_place returns {lat, lon, country} or None. country may be None for an area without a country. geocode_query_place accepts raw text including qualifiers such as Paris, Texas.

| Function | File | Purpose | Inputs | Outputs | Called by |
| --- | --- | --- | --- | --- | --- |
| build_gazetteer, _keep, _download | src/extraction/geocoder.py | Build compact local lookup data | GeoNames source files | TSV, snapshot/checksum JSON, row count | Module CLI |
| _load | same | Lazily load lookup indexes | Cached TSV | Gazetteer with feature/name/country/region maps | resolver, geopoint, analytics |
| normalize_name, _fixed | same | Normalize and resolve known aliases | Name/key | Normalized key or fixed result/evidence | geocode_place, geopoint, analytics |
| _score, _candidates | same | Generate ranked name matches | Feature info/name key | Base scores and feature candidates | _load, resolver, evidence |
| _evidence, _region_code, _qualifier | same | Extract context/qualifier support | Names or article text | Country/admin codes | geocode_place |
| _choose | same | Adjust scores and choose an entry | Key, region, evidence, allow_small | (result, status) | geocode_place |
| _cache | same | Load context-sensitive decisions | Snapshot and cache files | Cached lookup records | geocode_place |
| geocode_place | same | Resolve one place | Name and context | Point/country or None | geographical.georeference/geocode_dateline |
| geocode_query_place | same | Resolve a user location | Query place string | Point/country or None | query_analyzer |

**Execution flow:** prepare the downloaded extract once → lazy-load indexes → normalize name → look for explicit state/qualifier and known alias → build contextual evidence → check persisted name-plus-context key → score eligible candidates → choose a result and record status.

**Libraries:** urllib.request and zipfile get/read the GeoNames inputs; unicodedata and re normalize labels; hashlib tracks source and derived hashes; NamedTuple represents loaded features and indexes; math.log10 provides a population-based preference; lru_cache avoids repeated loading.

**Design decisions:** the handout explicitly allows offline GeoNames, avoiding the time/rate limits of online geocoding for the full corpus. _keep selects supported countries, areas and populated features to reduce lookup noise. Use population, feature type and main/alternate names for base scores, then adjust for contextual countries, states and qualifiers. Small places need evidence unless allow_small is true for a query/dateline. Historical names such as Soviet Union and West Germany reflect 1987. REGIONS fixes neutral Persian Gulf coordinates; U.S. Gulf is separate. The persisted JSONL header includes rules version and extract checksum. Direct fixed aliases can return without a cache entry.

**Difficult references:** _load constructs names → (feature ID, main-name flag) and feature ID → Place maps; normalize_name removes accents/punctuation and casefolds; _choose gives qualifiers/context extra score and uses numeric IDs for ties; _cache rejects stale snapshot/rules headers; geocode_place computes the reduced relevant context before forming the key.

**Questions:**

1. **What is the difference between NER and geocoding?** NER proposes a surface form; geocoding chooses its geographic identity and coordinates.
2. **Why log10 population?** The logarithm dampens large population differences; type and context can still influence the ranking.
3. **How does Salvador resolve?** Nearby text/dateline evidence such as Bahia or Brazil supports the Brazilian city over an alternative unless context favors the other.
4. **How can Georgia be ambiguous?** Candidate features may be in different countries/administrative regions. Context changes their ranking and close alternatives can be recorded as ambiguous.
5. **Why is Persian Gulf a local alias?** The fixed region entry supplies neutral coordinates for the handout's Q2 and related surface forms without assigning a country to the gulf.
6. **What is cached?** Decisions with normalized name, relevant context and allow_small; the header invalidates them when the snapshot or rules version changes.
7. **Why does a query place use allow_small?** An explicit user location is stronger evidence that a named small place is intended.
8. **What does country=None mean?** A resolved area such as a sea can have coordinates without a country; nested analytics preserves that identity.
9. **What if the name remains unresolved?** Omit the document georeference, or return the query warning via the analyzer. Do not fabricate coordinates.

## SCRUMIR-11 — MiniLM embeddings

**Purpose:** create 384-dimensional semantic vectors for articles and query text in the same model space.

**Inputs and outputs:** normalized nonempty strings enter embed_texts; it returns vector lists. embed_articles returns aligned vectors or None plus the number of truncated inputs. embed_query returns a vector or None if blank.

| Function | File | Purpose | Inputs | Outputs | Called by |
| --- | --- | --- | --- | --- | --- |
| normalize_text | src/extraction/embeddings.py | Normalize Unicode/whitespace | Text | Clean string | document_text, embedding and truncation functions |
| document_text | same | Combine title first and body | Article dict | Normalized text | embed_articles |
| _load_model | same | Load pinned model once | None | SentenceTransformer | count_truncated_texts, embed_texts |
| count_truncated_texts | same | Measure inputs exceeding limit | Text sequence, batch size | Count | embed_articles |
| embed_texts | same | Encode batch | Nonempty strings, batch size | 384-float vectors | embed_articles, embed_query |
| embed_articles | same | Align document embeddings | Article sequence, batch size | (vectors/None, truncated count) | indexer._documents, preflight |
| embed_query | same | Encode just search text | Query text | Vector or None | ranking.collect_candidates |

**Execution flow:** normalize Unicode and whitespace → combine title/body or use query text → skip blank texts → count tokenizer lengths for article stats → encode with the same model and default batch size 32 → convert arrays to lists → restore article alignment.

**Libraries:** sentence-transformers runs all-MiniLM-L6-v2; its tokenizer/model stack uses Transformers and PyTorch; NumPy output is converted via tolist for JSON-compatible vectors. lru_cache caches the model loading result. The implementation does not manually lower-case or stem embedding text.

**Design decisions:** model name and exact commit revision are pinned. The 384 dimension comes from the selected model architecture, and is validated at load and stored in mapping.json. Its default maximum input length is 256 word pieces. The title is placed first so the beginning of a long article retains the headline. Each nonempty article has one vector; chunking was excluded by the agreed initial design. The model is loaded lazily; empty title/body skips the vector field.

**Difficult references:** MODEL_NAME, MODEL_REVISION and VECTOR_DIMENSION; count_truncated_texts with tokenizer truncation=False and return_length=True; embed_texts with normalize_embeddings=False; the next(vectors) expression in embed_articles keeps blank article IDs aligned. Exact cosine is calculated later in ranking.semantic_score.

**Questions:**

1. **Why use the same embedding model for document and query?** Their vectors must represent meaning in the same coordinate space to compare cosine similarity.
2. **Is 384 an arbitrary Elasticsearch parameter?** No. MiniLM returns 384 features, and mapping dimensions must match.
3. **Why different preprocessing for BM25 and embeddings?** BM25 uses analyzed lexical terms; the pretrained tokenizer receives consistently normalized natural language.
4. **What is truncated?** Input text after the model's 256-word-piece limit, including special tokens. It is not a document count or a character limit.
5. **Why title first?** The most prominent headline remains within the truncated prefix for long articles.
6. **Why omit a vector for an empty article?** There is no text signal; the article still indexes and can be retrieved using other permitted signals.
7. **What does batching improve?** Inference throughput and resource use while keeping one output vector per input.

## SCRUMIR-12 — Elasticsearch mapping and analyzers

**Purpose:** define exact field types and lexical analysis before indexing, so search, date ranges, spatial queries and nested counts have predictable semantics.

**Inputs and outputs:** src/indexing/mapping.json contains settings and mappings; Elasticsearch uses them to create the single reuters21578 index and its inverted, typed and vector fields.

| Function | File | Purpose | Inputs | Outputs | Called by |
| --- | --- | --- | --- | --- | --- |
| _recreate | src/indexing/indexer.py | Create target index with explicit definition | Client, approved name, mapping/settings dict | Created index | build_index |
| build_search_query | src/retrieval/query_builder.py | Query analyzed title/content | Analyzed query, variant | Elasticsearch DSL | ranking.collect_candidates |
| autocomplete | src/retrieval/autocomplete.py | Use title.autocomplete | Prefix | Title list | API endpoint |
| top_georeferences_with_warnings | src/analytics/georeferences.py | Aggregate typed nested fields | Query or None | Place response | API endpoint |
| MappingTests.test_handout | tests/test_mapping.py | Verify expected analyzed tokens | Live disposable index | Assertion | unittest |

**Execution flow:** load settings and mappings JSON → validate target and create index → Elasticsearch analyzes text and indexes other fields according to declared types → verify using _analyze and field-type checks.

**Libraries:** Elasticsearch provides English, standard and custom analyzers, token filters, date/nested/geo_point/dense_vector types. The Python client sends mapping and _analyze calls.

**Design decisions:**

- title uses the English analyzer plus keyword subfield for exact sorting/collapse and autocomplete subfield using edge n-grams of 3–15 characters. The autocomplete search analyzer is standard, avoiding query-time n-gram explosion.
- Content analyzer strips HTML, uses the standard tokenizer, lowercases, removes English stopwords and tokens shorter than three characters, then applies Porter stemming.
- id, places/topics and country labels are keyword fields. Publication date has the exact handout format. Temporal value accepts partial ISO precision; start/end are dates. Authors, temporal expressions and georeferences are nested to keep each object's fields associated.
- geopoint and georeferences.location are geo_point; content_vector is indexed dense_vector with 384 dimensions and cosine similarity. Strict dynamic mapping rejects unexpected fields. One primary shard and zero replicas suit this local single-node assignment.

**Difficult references:** mapping.json settings.analysis and mappings.properties; indexer._recreate; tests/test_mapping.py; handout _analyze evidence in docs/analyze-results.json.

**Questions:**

1. **What is an analyzer?** A chain of character filters, a tokenizer and token filters that creates searchable terms.
2. **What does the handout HTML example become?** Porter analysis yields [shower, continu, throughout, week, bahia].
3. **Why three title representations?** Stemmed title for retrieval, raw keyword for collapse/ties, and prefix tokens for autocomplete.
4. **Why nested fields?** A location and country from the same mention must match together, without crossing different objects in one article.
5. **Why geo_point and date instead of strings?** Elasticsearch can correctly compare distances, typed date ranges and calendar buckets.
6. **Why strict mapping?** Unexpected document fields fail at indexing instead of silently becoming a different schema.
7. **Why use _analyze evidence?** It verifies actual Elasticsearch tokenization with the selected configuration, not assumed output.

## SCRUMIR-13 — Representative article geopoint

**Purpose:** choose one defensible location for spatial ranking while preserving all extracted nested mentions.

**Inputs and outputs:** an enriched article with dateline, title, content, georeferences and original PLACES; select_geopoint returns (point or None, source or None). Sources are dateline, body and places_centroid.

| Function | File | Purpose | Inputs | Outputs | Called by |
| --- | --- | --- | --- | --- | --- |
| select_geopoint | src/indexing/geopoint.py | Apply required fallback order | Article | Point/source tuple | indexer._documents |
| _point | same | Validate coordinates | Location mapping | lat/lon or None | select_geopoint, _country_point |
| _body_mentions | same | Obtain body-only votes plus context | Article, candidate names | Resolved body mentions | select_geopoint |
| _country_point | same | Resolve only a country row | First Reuters label | Point or None | select_geopoint |
| geocode_dateline, extract_places, georeference | src/extraction/geographical.py | Reuse extraction and geocoding | Dateline/article/body text | Resolved mentions/point | select_geopoint, _body_mentions |

**Execution flow:** try geocoded dateline → if unresolved, count body mention coordinates → if no valid body point, look up the first PLACES country centroid → otherwise return None.

**Libraries:** collections.Counter counts repeated coordinates and resolves equal frequencies by first encounter. Geographic extraction and the cached GeoNames indexes are reused.

**Design decisions:** a representative point approximates where an article concerns. The dateline is the handout's preferred location; title mentions may guide disambiguation but must not add body votes. Identical coordinates combine aliases. Original PLACES may only supply the third fallback, after extraction; the existing country lookup avoids substituting a city for a country or silently mapping a historical state to a current successor. None is allowed and yields zero spatial score when requested.

**Difficult references:** _body_mentions resolves body names with contextual title hints; Counter counts coordinate pairs; _country_point uses the geocoder's country index; _point rejects invalid coordinates while accepting valid zero; select_geopoint returns the provenance label.

**Questions:**

1. **Why only one point?** The handout requires a representative geopoint for spatial ranking; the separate nested list retains multiple geographic mentions.
2. **Why does the dateline win?** It is the specified first fallback and often indicates the reporting location.
3. **Can the title outvote the body?** No. It may guide disambiguation; only body mentions are counted for the second fallback.
4. **Why group equal coordinates?** Different names can refer to the same actual place.
5. **When are PLACES labels used?** Only after dateline and body fallback fail. Use the first country label's point.
6. **Why record geopoint_source?** It explains which fallback produced the point and supports error review.
7. **What happens if location is unknown?** The article is still indexed with no point; temporal, lexical and semantic signals remain available.

## SCRUMIR-14 — Bulk indexing and safe rebuild

**Purpose:** combine the parser, extraction, embeddings and mapping into a re-runnable Elasticsearch index of all 21,578 unique articles.

**Inputs and outputs:** directory of 22 Reuters files, approved index name, existing NLP/cache assets and local ES. build_index returns the verified indexed count. It writes summary.json and failures.jsonl under data/processed/indexing.

| Function | File | Purpose | Inputs | Outputs | Called by |
| --- | --- | --- | --- | --- | --- |
| build_index | src/indexing/indexer.py | Coordinate safe rebuild | raw_dir, index_name | Indexed count and reports | --rebuild CLI |
| _check_inputs | same | Preflight corpus, hashes and models | Raw path | Parser stats or failure | build_index |
| _recreate | same | Guard target and create explicit mapping | Client/index/definition | Target index | build_index |
| _batches | same | Yield bounded article groups | Iterator, batch size | Lists | _populate |
| _documents | same | Add enrichment aligned to IDs | Batch, counts | Enriched document list | _populate |
| _populate | same | Bulk index and account for failures | Client, target, articles, expected count, failure file | Counts incl. ES count | build_index, disposable test |
| _verify | same | Assert complete corpus ingestion | Counts, expected | Success or error | build_index |

**Execution flow:** check local endpoint/server and mapping → preflight corpus IDs, GeoNames hash and models → replace only approved index → parse articles in blocks of 1,000 → enrich each block → stream bulk writes and record item failures → refresh → verify actual count.

**Libraries:** elasticsearch.helpers.streaming_bulk yields per-item outcomes; itertools.islice bounds batches; Counter gathers source/vector/truncation statistics; hashlib.file_digest verifies gazetteer provenance; perf_counter measures rebuild runtime.

**Design decisions:** preflight re-reads the corpus before deleting the index so malformed inputs cannot unnecessarily erase existing data. _recreate verifies the server and refuses aliases, aliased indexes and data streams. The exact ID is used as Elasticsearch _id so duplicate creation is detectable. _documents explicitly passes title/content/dateline to geo extraction without PLACES. Align georeference lists and vectors to the original batch; omit the vector key for truly blank articles. The fixed batch size meets the handout's 500–2,000 range.

**Difficult references:** _check_inputs uses set of IDs and verifies checksum; zip(..., strict=True) protects batch alignment; actions in _populate bind each document to its ID; streaming_bulk yields ok/response; refresh precedes count; _verify tests all three counts and failures.

**Questions:**

1. **Why preflight before deletion?** A missing model or file should fail before replacing a valid index.
2. **Why a generator of batches?** It controls memory and allows efficient bulk ingestion without holding every enriched vector.
3. **What happens when a bulk item fails?** The item ID/status/reason goes into failures.jsonl; the final verification refuses an incomplete rebuild.
4. **Why check unique IDs and ES count separately?** Successful requests alone could mask duplicates or mismatched target contents.
5. **Why explicit _id?** The original NEWID identifies a document consistently across extraction, retrieval and judgments.
6. **Why refresh?** Newly written documents must be searchable before checking the count.
7. **How can we test a rerun safely?** tests/test_indexer.py uses a disposable index twice and verifies a separate control index is unchanged.
8. **What is the measured result?** The integration report records 21,578 articles, zero failed writes, and 21,577 embedded articles. The missing vector belongs to empty text; the full build ran once in that audit.

## SCRUMIR-15 — Title autocomplete

**Purpose:** offer up to ten distinct original title suggestions for a prefix of at least three characters, including the required typo example.

**Inputs and outputs:** prefix string; autocomplete() returns a list of title strings. The HTTP wrapper includes warnings.

| Function | File | Purpose | Inputs | Outputs | Called by |
| --- | --- | --- | --- | --- | --- |
| autocomplete | src/retrieval/autocomplete.py | Search title prefixes, fuzzy fallback | Prefix | Up to 10 titles | api.get_autocomplete |
| get_autocomplete | src/api/main.py | Serve autocomplete contract | AutocompleteRequest | Suggestions/warnings | GET /autocomplete |
| updateSuggestions | frontend/app.js | Debounced browser prefix request | Current text field | Suggestion list UI | input event |

**Execution flow:** trim prefix → return empty under length three → exact title.autocomplete match with all input words → if no usable titles, try fuzziness AUTO with adjacent swaps → collapse duplicate title.keyword → output original display text.

**Libraries:** Elasticsearch Python client for the title match, collapse and sort; the edge n-gram analyzer supplies indexed prefixes; browser fetch requests suggestions asynchronously.

**Design decisions:** exact match first preserves relevant prefix results. The fuzzy fallback handles cocao vs cocoa, and AND requires both words in opec oil. Prefix length and result cap are contract rules. Use original title text (including uppercase) in the UI. The backend reports search timeouts rather than returning plausible partial results.

**Difficult references:** the for fuzzy loop; match.update with fuzziness/prefix_length/fuzzy_transpositions; collapse on title.keyword; sorted score/title; nonempty distinct titles.

**Questions:**

1. **Why does co return nothing?** Minimum prefix length is three.
2. **What do edge n-grams index?** Beginning fragments of each title token, of lengths 3–15.
3. **How does cocao return cocoa?** The fallback enables fuzzy matching with transpositions.
4. **Why exact first?** It suppresses broad fuzzy results when good exact prefixes exist.
5. **Why collapse by keyword?** Titles can repeat across articles; a distinct title should occupy one suggestion slot.
6. **Why AND for multi-word prefixes?** The search must match all entered words, e.g. OPEC and oil.

## SCRUMIR-16 — Shared query analyzer

**Purpose:** translate optional user text/time/place strings into the common normalized query that retrieval and analytics understand.

**Inputs and outputs:** raw dictionary with optional text, time, place and reference_date. analyze_query returns normalized strings, time_range, place_location and warnings. Unresolved values stay None and receive warnings; absent components are empty strings without warnings.

| Function | File | Purpose | Inputs | Outputs | Called by |
| --- | --- | --- | --- | --- | --- |
| analyze_query | src/retrieval/query_analyzer.py | Normalize and resolve tuple | Raw query dict | Analyzed dict and warnings | ranking.search, API post_search, analytics.build_filters, training |
| normalize_query_time | src/extraction/temporal.py | Reuse temporal rules | Time text/ref date | Inclusive range or None | analyze_query |
| geocode_query_place | src/extraction/geocoder.py | Reuse place resolver | Place text | Coordinates/country or None | analyze_query |
| active_signals | src/retrieval/query_builder.py | Select permitted resolved signals | Analyzed query, variant | Signal list | ranking, API _require_usable |

**Execution flow:** validate dict and strings → normalize whitespace → check optional reference date → call time/place extraction when requested → preserve normalized raw strings and resolved data with warnings.

**Libraries:** datetime.date checks valid ISO days. Both NLP systems are reused directly, keeping article and query interpretation consistent.

**Design decisions:** default reference date is 1987-10-20, the team's approved last corpus date. Query components are optional. The analyzer distinguishes omission from failed resolution using warnings, allowing callers to decide whether enough signal remains. It strips country metadata from the query point to maintain the agreed query schema. API validation handles malformed input; service policy handles unusable signals.

**Difficult references:** result.update with None ranges/points; optional reference date comparison against date.fromisoformat().isoformat(); warnings for unresolved time or place.

**Questions:**

1. **Why reuse extraction?** An article's date/place representation and a query's interpretation must be compatible.
2. **What is the default reference date and why?** 1987-10-20, the approved final publication date, so relative user phrases remain historically anchored.
3. **What if the time is invalid but the text is valid?** Retain the text, set time_range=None and return a warning.
4. **What if a query omits time?** No time signal and no warning for omission.
5. **Why can Q5 have no text?** Time and place are independently usable signals for C/D.
6. **Why not return HTTP status from the analyzer?** Its shared Python result supports different retrieval/analytics policies; HTTP handling belongs to the API layer.

## SCRUMIR-17/18 — Candidate query construction and retrieval

**Purpose:** select candidate streams independently and reproducibly according to the allowed signals of A–D.

**Inputs and outputs:** analyzed query, variant, Elasticsearch client/index. collect_candidates returns a dictionary keyed by article ID and the query vector (or None). Query-builder functions return Elasticsearch DSL dictionaries.

| Function | File | Purpose | Inputs | Outputs | Called by |
| --- | --- | --- | --- | --- | --- |
| active_signals, validate_variant | src/retrieval/query_builder.py | Enforce variant policy | Analyzed query, variant | Active signal list or validation error | ranking.search/collect_candidates/rank_candidates, API |
| bm25_query, build_search_query | same | Title-boosted lexical candidate request | Text or analyzed query/variant | Elasticsearch DSL | collect_candidates, lexical rescoring |
| build_semantic_query | same | kNN candidates | Query embedding | kNN request | collect_candidates |
| build_temporal_query | same | Nearest dates to inclusive range | Range, include_vector | Distance-sort request | collect_candidates |
| build_spatial_query | same | Nearest stored coordinates | Point, include_vector | Geo-distance-sort request | collect_candidates |
| _tie_breaks | same | Common candidate tie sorts | None | Date/numeric ID sort clauses | lexical/time/spatial builders |
| _hits | src/retrieval/ranking.py | Run a complete ES search request | Client, index, body | Hits or error | collect_candidates |
| collect_candidates | same | Obtain allowed streams, merge and rescore BM25 | Client, analyzed query, variant, index | Candidate dictionary and vector | search, training_tuning.rank_tuple |
| search | same | Public retrieval entry | Raw query, variant, limit, optional client/index/analyzed query | total/results/warnings | API and evaluation harness |

**Execution flow:** active_signals → build each permitted usable stream → request up to 500 per stream → merge by _id → rescore all union candidates on lexical query if hybrid BM25 active → pass union/vector to rank_candidates.

| Variant | Lexical | Semantic | Time | Place |
| --- | --- | --- | --- | --- |
| A | yes | | | |
| B | yes | yes | | |
| C | yes | | yes | yes |
| D | yes | yes | yes | yes |

Only resolved query components activate their allowed row/column signals. A/B on Q5 return empty with a warning instead of opening a useless search stream.

**Libraries:** Elasticsearch BM25, kNN, exists queries, _geo_distance sort and Painless script sort; datetime.date converts query bounds to epoch-day integers; MiniLM produces the semantic query vector.

**Design decisions:**

- Lexical search uses multi_match over title^3 and content^1. The 3:1 boost reflects the handout's stronger title weighting.
- Semantic kNN uses content_vector with k and num_candidates both 500; its results are approximate.
- Time selects the nearest publication days (zero distance within range) using Painless. Place selects nearest representative points using arc-distance sort without a radius cutoff. These streams can find candidates even if words match nothing.
- Independent unions avoid forbidden candidate leakage. D's candidates cannot be shared as A's baseline. Lexical rescoring uses an IDs filter and an optional BM25 should clause with minimum_should_match 0, so candidates that did not lexically match still receive the correct zero or below-cutoff lexical score.
- Temporal/spatial source fields include vectors only when semantic ranking is active. Date then numeric ID break ties in lexical/time/spatial candidate requests.

**Difficult references:** active_signals checks text and successful time/place resolution; _tie_breaks parses numeric ID in Painless; build_temporal_query calculates epoch day distance; build_spatial_query uses exists/geo_distance; collect_candidates uses setdefault for duplicate hits, then a separate lexical rescore and ID-set verification.

**Questions:**

1. **Why not use D's union when evaluating A?** A would benefit from semantic, temporal and spatial candidate selection, invalidating its BM25 baseline.
2. **Why up to 500 per signal?** This is the approved bounded candidate policy balancing coverage and reranking cost; it is not the final result limit.
3. **Why rescore BM25?** A semantic-only candidate may match a few lexical terms but be outside the lexical top 500. Its actual score is needed for fair fusion.
4. **What if BM25 finds no results?** C/D can still retrieve through resolved time/place; B/D can use semantic retrieval when text exists.
5. **Why not just merge ranked lists and stop?** The contract requires scoring every union candidate on all active permitted signals and normalizing over the variant's own union.
6. **Why is ES total not the returned total?** Search returns the unique candidate union size before limiting.
7. **What causes approximate kNN variation?** The backend's approximate candidate search can alter near-cutoff candidates. SCRUMIR-25 observed a Q2-B one-candidate difference with identical repeated top-10 scores; final sorting is deterministic for a fixed union.
8. **What is the distinction between analytics and candidates?** Analytics filters all matching articles; candidate retrieval chooses a bounded subset for soft scoring.

## SCRUMIR-18 — Hybrid ranking mathematics

**Purpose:** combine independent candidates with normalized scores, missing-signal handling and deterministic final ordering.

**Inputs and outputs:** candidate dictionary (ES hits with needed source fields and BM25 score), optional query vector, variant and analyzed query. rank_candidates returns ranked display dictionaries containing id, title, date, snippet, score and geopoint.

| Function | File | Purpose | Inputs | Outputs | Called by |
| --- | --- | --- | --- | --- | --- |
| normalize_bm25 | src/retrieval/ranking.py | Scale lexical scores | List of floats | [0,1] scores | rank_candidates |
| semantic_score | same | Compute exact normalized cosine | Document/query vectors | Score | rank_candidates |
| temporal_distance | same | Nearest range-bound day distance | Publication, range | Days or None | rank_candidates |
| geographic_distance | same | Great-circle distance | Document, query point | Km or None | rank_candidates |
| gaussian_score | same | Convert distance to closeness | Distance, positive scale | Score in [0,1] | rank_candidates |
| rank_candidates | same | Fuse and order | Candidate union/vector/variant/query | Ranked display results | search, training_tuning.rank_tuple |

**Execution flow:** identify active signals → collect min/max BM25 across the whole union → for each document compute every permitted score → weighted average with active weights divided by their sum → stable sort by ID, date, final score → caller slices to limit.

**Libraries:** math performs cosine dot-product arithmetic, radians/trigonometry, and exp; datetime uses calendar days. No separate distance or ranking library is required.

**Design decisions and formulas:**

- BM25 min-max: (score − minimum)/(maximum − minimum). Equal positive scores become 1; equal zero scores become 0. This puts lexical values on a comparable scale.
- Cosine: dot(d,q)/(length(d)×length(q)). Clamp floating-point drift to [-1,1], then (cos+1)/2. Missing vectors give zero. Exact cosine is computed even for candidates obtained through BM25/time/place. Zero-norm vectors are considered invalid.
- Temporal distance: max(0, start−day, day−end), using days. Within the query range it is zero.
- Spatial distance: Haversine great-circle formula on a sphere with Earth radius 6371.0088 km, converting angles to radians and bounding the intermediate value before asin.
- Gaussian closeness exp(-0.5 × (distance/scale)^2). At zero distance score is 1, at one scale about 0.6065. Missing document date/point contributes zero. One scale is not a hard radius or date cutoff.
- Starting parameters were 0.40/0.30/0.15/0.15 weights, 7 days and 500 km. The approved reassessed T1–T4 training grid selected D19 (0.30/0.30/0.20/0.20, 7 days, 500 km). The measured training results and methodology are saved in evaluation/tuning_record.json. These parameters are frozen for the final evaluation.
- Renormalize weights for only active query components. A missing document field gets zero on its active signal without removing that query weight. Stable sorts make score descending the primary key, date descending secondary and numeric ID ascending tertiary.

**Worked example:** for Q5, both text signals are absent. C/D use the time and place streams. The active weights are 0.15 and 0.15, normalized to 0.5 and 0.5. For an article with zero day distance and 500 km distance, the score under defaults is approximately 0.5×1 + 0.5×0.6065 = 0.8033. This is a hand-calculated illustration, not a measured result.

**Difficult references:** normalize_bm25 equal-score guard; semantic_score length/norm checks and cosine rescale; geographic_distance Haversine expression; rank_candidates weight_total, single-active-signal branch, score dictionary and final stable sorts. Explain why the result limit is applied only after ranking.

**Questions:**

1. **Why normalize BM25 and cosine?** Raw BM25 scale is not naturally comparable to semantic similarity, temporal and spatial scores.
2. **What does a negative cosine mean after rescaling?** It maps to the lower half of [0,1]; cosine 0 maps to 0.5.
3. **Why use Gaussian decay?** Gradual preference for closer events and places without imposing hard cutoffs.
4. **What happens at a date inside the requested month?** Distance is zero and the temporal score is one.
5. **What is Haversine distance?** Great-circle distance on a spherical Earth using radians, output in kilometers.
6. **Why divide by active weight sum?** Missing query signals should not reduce every document's attainable score. Missing document fields still receive zero on those active requested signals.
7. **Why is A's final score simply its BM25 normalization?** It has only one permitted active signal.
8. **Why sort three times?** Python sorts are stable; sorting least-important key first preserves the exact tie order when later sorts tie.
9. **Give a real ranking-change example.** Integration evidence records article 1, BAHIA COCOA REVIEW, Q1 rank 10 in A, 3 in C and 1 in D under the experimental parameters. Its publication date is in February. Re-read the evidence before claiming any measured effectiveness.
10. **Why do measured metrics need judgments?** A plausible ranking or changed top result does not establish relevance quality across 15 queries.

## SCRUMIR-19 — Geographic and timeline analytics

**Purpose:** display whole-collection or filtered geographic mention frequency and daily publication counts.

**Inputs and outputs:** optional raw query tuple or None. Geographic response {places: [{name,count,location}], warnings}; timeline response {buckets: [{date,count}], warnings}. The list-only functions remain available for Python handoffs. top_reuters_places produces editorial label counts for the report.

| Function | File | Purpose | Inputs | Outputs | Called by |
| --- | --- | --- | --- | --- | --- |
| build_filters | src/analytics/_filters.py | Build full-index parent filters | Query or None | DSL query and warnings | aggregate |
| _place_metadata, _place_filter | same | Recover resolved identity and build nested match | Name and analyzed point | Metadata/nested clause or None | build_filters |
| aggregate | same | Execute ES aggregations | Raw tuple, aggregation spec | Aggregations and warnings | both analytics modules |
| top_georeferences_with_warnings | src/analytics/georeferences.py | Count places and coordinates | Query or None | Place response | API, list wrapper |
| top_georeferences, top_reuters_places | same | List interface and editorial comparison | Query or none for global comparison | Lists | Tests/README report commands |
| daily_counts_with_warnings, daily_counts | src/analytics/timeline.py | 237-day histogram and list interface | Query or None | Response/list | API/list wrapper and tests |

**Execution flow:** analyze query → combine usable parent clauses with AND → run one size=0 Elasticsearch aggregation → extract bucket values into the contract response → return matching warnings.

**Libraries:** Elasticsearch bool/filter, nested, terms, reverse_nested, geo_centroid, geo_bounding_box and date_histogram; the local geocoder indexes supply place identity; transport errors are propagated so FastAPI can report 503.

**Design decisions:**

- Analytics uses publication-date ranges and matching analyzed text terms (any text token), with AND across supplied usable components. No candidate limit or ranking score applies.
- Countries match normalized country labels of a nested mention. Cities and regions match the analyzed point and country (including missing country for countryless areas) in the same nested mention. POINT_STEP accounts only for geo_point storage rounding; it is not a search radius.
- Unknown supplied components are skipped when another filter remains, with a warning. If none can be applied, UnresolvedFilters becomes HTTP 422. The genuinely empty tuple selects the entire corpus.
- Top places uses a nested terms aggregation, orders by a reverse_nested parent count and then name, and averages mentions with geo_centroid. Repetitions in one document contribute one parent to the count but can influence the centroid.
- Timeline uses calendar_interval 1d, min_doc_count 0, extended and hard bounds to show 26 February–20 October 1987, even when the query matches no articles.
- top_reuters_places counts editorial parent fields independently. It is evidence for comparing different representations of geography and does not influence extraction or ranking.

**Difficult references:** _place_metadata reconstructs country/point identity using geocoder name lookups, comparing coordinates; _place_filter uses one nested clause so country and location cannot come from different mention objects; aggregate carries warnings on exceptions; reverse_nested "articles" orders terms by parent count; BOUNDS and hard upper bound of 1987-10-21 define the histogram interval.

**Questions:**

1. **Why nested and reverse_nested together?** Nested groups mentions by surface name; reverse_nested returns distinct parent articles for each name.
2. **What if a place occurs five times in one article?** That bucket receives one parent count. The repeated points still participate in its centroid.
3. **Why not use the representative geopoint for map place counts?** The map measures extracted mentions, whereas representative geopoint supports spatial ranking.
4. **Why can map/timeline counts differ from search total?** Analytics uses all matching parents under AND filters; search returns a bounded soft-ranked candidate union.
5. **Why no geographic radius?** The approved analytics identity filter matches a country or explicit nested point/country pair. Gaussian distance belongs to ranking.
6. **How are zero-count days included?** min_doc_count=0 and extended_bounds cover days with no matches; hard bounds keep the collection interval.
7. **What does a failed place-only filter do?** Raises UnresolvedFilters and returns 422; it never expands to the entire index.
8. **How were counts independently verified?** SCRUMIR-25 compared the full unfiltered 237-day sum of 21,578 and top surface names with an independent scan, and filtered sums with parent counts.

## SCRUMIR-20 — FastAPI and request/response models

**Purpose:** present the four search and analytics services through consistent HTTP routes, validate inputs and serve the static frontend.

**Inputs and outputs:** GET /autocomplete?q=... and POST /search, /georeferences, /timeline with optional text/time/place. Search also accepts variant A–D, limit 1–100 and reference_date. Successful responses return the agreed typed JSON plus warnings. Malformed/unusable requests return 422; unavailable services return 503.

| Function / class | File | Purpose | Inputs | Outputs | Called by |
| --- | --- | --- | --- | --- | --- |
| AutocompleteRequest, QueryRequest, SearchRequest | src/api/schemas.py | Strict request validation | Raw request fields | Validated model or error | FastAPI route machinery |
| SearchRequest.valid_reference_date | same | Verify calendar ISO date | Reference string | Same string or validation error | Pydantic validation |
| SearchResponse, AutocompleteResponse, GeoreferencesResponse, TimelineResponse | same | Shared return schemas | Result dictionaries | Validated API response | FastAPI response_model |
| get_autocomplete | src/api/main.py | Suggest titles | AutocompleteRequest | Suggestions + warnings | GET /autocomplete |
| post_search | same | Analyze once, search | SearchRequest | Ranked result response | POST /search |
| _require_usable | same | Check globally usable signals | Analyzed query | Success or ApiProblem | post_search |
| post_georeferences, post_timeline | same | Delegate filtered analytics | QueryRequest | Places or buckets response | Corresponding POST routes |
| _call | same | Map controlled service errors | Callable, args, kwargs, optional warnings | Result or ApiProblem | Four routes and analyzer call |
| _error, exception handlers | same | Common JSON HTTP error | Status/error/warnings or exception | JSONResponse | HTTP framework |
| ApiProblem | same | Carry intentional HTTP error | Status, message, warnings | Exception object | _require_usable, _call |

**Execution flow:** HTTP request → Pydantic validation → route calls business logic → analyzer where needed → retrieval or analytics → response model validates shape → JSON → browser. Error handlers catch validation, known HTTP or unexpected service failures. StaticFiles mounted last serves the existing page and assets.

**Libraries:** FastAPI maps Python functions to routes and produces OpenAPI/Swagger; Pydantic performs strict request and response checks; Starlette static files and JSONResponse serve assets and common errors; logging records unexpected backend exceptions.

**Design decisions:** use strict types and forbid extra fields to catch typos and invalid client input. Search passes its analyzed tuple into ranking.search so expensive resolution is performed once. _require_usable checks D's allowed signals to distinguish an unusable request from a valid Q5 with no text for A/B. Analytics performs its own filter policy. The common error body retains warnings, hides internal exception details and preserves framework status. Static files are served on the same origin, so frontend relative URLs work without a second web server or CORS configuration. In this documentation task, Pydantic model and route descriptions are code comments to avoid altering generated OpenAPI metadata.

**Difficult references:** model_config strict/extra=forbid; SearchRequest limits and Literal variants; model_dump(exclude_unset=True); post_search's analyzed_query handoff; order of exception branches in _call; app.mount after the API routes.

**Questions:**

1. **Why FastAPI plus Pydantic?** Four compact routes benefit from validated data shapes and automatically generated API documentation.
2. **Why include warnings on every response?** The frontend needs to show partially unresolved components without discarding usable results.
3. **When is 422 appropriate?** A malformed request or no usable signal for any variant; also an analytics request whose supplied filters all fail.
4. **Why does Q5-A return 200 rather than 422?** The request is valid for C/D; A's allowed text signal is missing, so it returns an empty ranking with a warning.
5. **When is 503 appropriate?** A required backend such as Elasticsearch, a model or gazetteer is unavailable.
6. **Why not normalize twice?** The route has already established the usable query; passing the result avoids redundant geocoding/time resolution.
7. **Why mount static files last?** The catch-all path must not take precedence over the four actual API routes and docs.
8. **What happens to unexpected errors?** The server logs them and returns a generic 500 response rather than exposing internal details.

## SCRUMIR-21 — Frontend search, map and chart

**Purpose:** give a simple offline-capable web interface for the project's four services and the five handout query buttons.

**Inputs and outputs:** typed values and search controls, or preset Q1-Q5 button tuples. The page requests real JSON responses and displays title suggestions, ranked list, map, timeline and warnings. Optional ?mock mode uses sample responses for UI development.

| Function | File | Purpose | Inputs | Outputs | Called by |
| --- | --- | --- | --- | --- | --- |
| api | frontend/app.js | Shared request/error handling | Relative path, optional JSON body | Promise of ok/data or error/warnings | All four loaders |
| queryTuple, analyticsFilters | same | Read text/time/place and omit blanks for analytics | Form values/tuple | Query object | runSearch |
| updateSuggestions | same | Title suggestions | Current text prefix | Updated list | Debounced input |
| closeSuggestions, highlightSuggestion, chooseSuggestion | same | Manage suggestion selection | Current selection/title | UI state/form value | Keyboard/mouse events and search |
| runSearch, renderResult | same | Fetch/display ranked articles | Form tuple and controls/API result | Ranked rows, map overlay, status | Form submit/example buttons |
| loadMap, drawPlaces | same | Fetch/draw top places | Filters/place buckets | Map markers/table/warnings | loadAnalytics |
| loadTimeline, drawTimeline, niceStep | same | Fetch and draw histogram | Filters/buckets/chart size | Daily chart/table/status | loadAnalytics, resize |
| drawBaseMap, project, drawResultMarks | same | Render land and representative point overlay | Points/results | SVG elements | start, map rendering, search |
| start, loadAnalytics | same | Initialize page and launch analytics | Initial filters or mock mode | Updated interface | IIFE, runSearch, Clear |
| mockFetch, search, analytics | frontend/mock.js | Controlled sample response shapes | Relative route, body | Promise of mock JSON | app.api in mock mode |
| el, svgEl, setStatus, showWarnings | frontend/app.js | Create/readable DOM and status elements | Tags/attributes/text | DOM nodes and status updates | Render functions |

**Execution flow:** load static HTML and map data → initialize optional mock adapter → draw base map and unfiltered analytics → debounce typing for autocomplete → submit tuple and variant controls → load map/timeline independently and ranked search → render each returned view with warnings.

**Libraries:** plain browser HTML/CSS/JavaScript, fetch and DOM APIs. SVG builds the map and timeline locally. Natural Earth land outlines provide public-domain shape data in world_land.js. The app has no frontend package install or CDN requirement.

**Design decisions:** use the four same-origin routes, so the page works on any chosen FastAPI port. Keep publication time as displayed source text without converting to local time. Create nodes with textContent so raw Reuters angle brackets remain plain text. The latest request counters ignore late older asynchronous responses, and Clear invalidates pending search replies. A separate map overlay draws representative search-result points; top-place bubbles show extracted mention counts. Map labels and hover details support reading the geographic output. The date chart uses 237 returned buckets, one hit area for hover, and a table for detailed counts.

**Difficult references:** api() normalizes HTTP/network errors; updateSuggestions uses 200ms debounce and request IDs; runSearch increments latest.search even on an empty query; project transforms longitude +180 and 90-latitude into SVG coordinates; drawPlaces groups nearly identical coordinates for markers while keeping separate table rows; drawTimeline computes bar heights and readable axis ticks from the bucket values; mock.js clearly simulates filtering rather than measuring IR scores.

**Questions:**

1. **Why use one shared api() function?** It defines a consistent request and error handling path for all four services.
2. **What do the request counters prevent?** A slower response to an old query cannot replace the latest search/map/chart result.
3. **Why debounce autocomplete?** Avoid making a request for every rapidly typed character, while still suggesting from length three.
4. **How do Q1-Q5 work?** HTML data-q tuples fill the input values and call the same runSearch path as ordinary form submission.
5. **What does a blue map bubble represent?** An extracted place's parent article count and centroid; orange markers represent returned articles' representative points.
6. **Why does project() reverse latitude?** SVG y increases downward, whereas north is positive latitude.
7. **How does the timeline get zero days?** The backend returns the complete histogram; JavaScript plots the supplied counts rather than inventing missing values.
8. **What's special about ?mock?** It loads sample data and a fake fetch implementation to verify UI states offline. Its ranks and filtered counts are illustrative only.
9. **Why same-origin requests?** FastAPI serves HTML and APIs on the same host/port, so relative URLs are sufficient.
10. **Can the reference date field affect analytics?** Currently it is sent only to search because the approved public analytics request accepts just the text/time/place tuple. Analytics uses the default query reference.

## SCRUMIR-22 — Extraction quality and manual annotation

**Purpose:** measure the geographic and temporal extractors directly, separately from the search engine's relevance ranking.

**Inputs and outputs:** the original corpus with Reuters editorial country labels, frozen extraction predictions for 500 sampled eligible articles, and manually reviewed temporal labels for 50 seeded articles plus the separate handout example. Produces precision/recall/F1 summaries, temporal detection/normalization accuracy and error records.

| Function | File | Purpose | Inputs | Outputs | Called by |
| --- | --- | --- | --- | --- | --- |
| sample_place_ids, predict_places | evaluation/extraction_eval.py | Choose eligible sample and blind predictions | Corpus, seed/size | IDs, frozen prediction rows | places_predict |
| places_predict, places_score | same | Freeze predictions then compare labels | Saved data/corpus | Prediction file and metric/error report | CLI |
| predicted_countries, reuters_code | same | Normalize countries | Frozen rows, dateline toggle | Unique Reuters country codes | places_score |
| set_metrics, _prf | same | Compute micro/macro and count-based P/R/F1 | Gold/pred sets or counts | Metric dicts | places_score, temporal_metrics |
| sample_time_ids, time_sheet | same | Prepare manual sample | Corpus/seed/config | IDs and annotation/reading files | CLI |
| annotator_data, write_annotator_data | same | Generate human-only reading data | Articles/IDs | JavaScript source data file | time_sheet, time-tool CLI |
| validate_annotations, match_expressions | same | Validate and pair extracted/gold spans | Reviewed annotations, articles, predictions | Errors or matched/missed/spurious lists | time_score, temporal_metrics |
| temporal_metrics, time_score | same | Score detection and normalization | Gold and extracted spans | Metric/error files | CLI |
| loadStore, expressionRow, renderMain | evaluation/extraction/temporal_annotator.html | Save/render manual entries | Article source and human selections | Local state and annotation UI | Page startup/edits |
| download/load event handlers | same | Export/merge teammates' labels | Human-reviewed entries or JSON files | Annotation JSON/local merged state | Buttons/file picker |

**Execution flow:** geographic: sample eligible labelled IDs with seed 42 → remove PLACES from extractor input → freeze predicted mention countries and separate dateline result → reopen original labels for scoring → compute per-label and global metrics. Temporal: seed 43 → export source text and blank annotation sheet → Basel identifies and resolves dates blind, with Ali reviewing uncertain cases → validate reviews → run extractor → exact-first or overlapping surface pairs → compare bounds/value and save errors.

**Libraries:** random.Random supplies isolated reproducible seeded sampling, Counter accumulates true/false positives/negatives, datetime validates dates, and JSON/JSONL files preserve evidence. Browser localStorage, Blob and file input allow an offline annotation page with no NLP inference in it.

**Design decisions:**

- Geographic predictions from extraction are held apart from Reuters PLACES-derived representative geopoint fallback. PLACES only define eligible sample and later gold set. Country name aliases map to consistent Reuters codes.
- Micro precision = total TP/(TP+FP), recall = total TP/(TP+FN), F1 harmonic mean; macro averages each label's metrics, with zero for an empty denominator. Saved results contain text-only and text-plus-dateline variants. The report currently marks text-plus-dateline primary; the team should report both and clarify the course's title/body extraction scope.
- Temporal annotations are manually reviewed, including no-expression articles; the required handout case is reported separately. Exact surface matching ignores case/spacing. Lenient matching allows one substring contained in the other. Consume pairs once, then separately assess normalized start/end and value.
- The annotation UI is helper tooling, not the source of predicted dates. It provides manual entries, calendar conveniences, review flags and conflict-aware file merge. Python validation is authoritative.

**Difficult references:** sample_place_ids and sample_time_ids use numeric ID ordering before seeded sampling; blind in predict_places empties PLACES; set_metrics updates Counters from set intersection/differences and computes per-label means; match_expressions prioritizes exact spans, consumes pairs then returns unmatched entries; temporal_metrics uses lenient matches for normalization denominator; time_score's separate handout report.

**Questions:**

1. **Why evaluate extraction separately from search?** The extraction module can find or normalize entities incorrectly even when a query's overall article ranking looks good.
2. **Why sample only articles with Reuters PLACES labels?** They provide available country reference labels for geographic comparison.
3. **What is data leakage here?** Providing gold Reuters PLACES to the extractor or disambiguator, or including the editorial centroid fallback in extraction predictions.
4. **Why micro and macro F1?** Micro weights all article-label incidences; macro treats each country label equally, useful for skewed labels.
5. **Why report both text-only and text-plus-dateline scores?** Including a geocoded reporting city is a different prediction policy from title/body mentions; disclose the difference.
6. **Why exact and lenient temporal detection?** They distinguish boundary accuracy from a partial surface match; normalization is evaluated separately.
7. **Why can't we use automatic temporal predictions as human gold?** That would measure agreement with the same system rather than correctness against manual reference labels.
8. **Are blank annotations complete?** No. The reviewed flag is required even when a reviewed article contains zero expressions.
9. **Why store error examples?** They support analysis of missed mentions, ambiguous names, spurious matches and incorrect date normalization rather than reporting unexplained aggregate scores.

## SCRUMIR-18 — Separate training and grid tuning

**Purpose:** select experimental weights and spatial/temporal decay scales on fixed training tuples before judging the 15 evaluation queries.

**Inputs and outputs:** evaluation/training_queries.json T1–T4, approved starting parameter grid, live index and Baraa's reviewed training CSV. prepare writes rankings, pool, blank master and complete Baraa-all.csv assignment. score writes scores.json and proposed_tuning_record.json. It does not automatically change ranking constants.

| Function | File | Purpose | Inputs | Outputs | Called by |
| --- | --- | --- | --- | --- | --- |
| training_queries | evaluation/training_tuning.py | Verify fixed training tuples | Stored files | T1–T4 | prepare, load_run |
| rank_tuple | same | Collect independent candidates once; rerank grid | Client, training query | Normalized query and rankings | prepare |
| pool_pairs, fetch_pool | same | Union top-20 pairs; fetch original fields | Ranked results/pairs, client | Sorted pairs/full article rows | prepare |
| template | same | Adapt pool to shared blind rows | Run, pool | Blank rows | prepare, import_grades |
| prepare | same | Save training experiment | Fresh run directory | Ranking/pool/CSV artifacts | CLI prepare |
| load_run, import_grades | same | Validate saved content and human labels | Directory, CSV paths, run/pool | Run/pool and judgment map | score |
| measure | same | Score each D configuration | Saved results, grades | Grid results and best configuration | score |
| score | same | Save training results and proposal | Run directory, grade CSVs | Scores and proposed frozen parameters | CLI score |

**Execution flow:** validate training queries and provenance → analyze and retrieve A/B/C/D per tuple → evaluate 36 D configs on the fixed D candidates → pool the top 20 of each config and A/B/C baselines → assign the full blinded training pool to Baraa → Ali reviews flagged cases and a spot check → verify run and adjudicated CSV → calculate mean training nDCG@10 → select first maximum by grid order → Baraa coordinates review and freezing of the selected parameters.

**Libraries:** a nested Python comprehension builds the grid. unittest.mock.patch.multiple temporarily changes ranking constants inside this standalone training process and restores them even on failure. statistics.mean averages training scores. csv, json and hashlib preserve run identity, and Elasticsearch mget fetches full article fields for blind judgments.

**Design decisions:** four weight combinations × three temporal scales × three spatial scales = 36. Candidate retrieval does not depend on these score weights/scales, so collecting each variant once avoids rerunning candidate requests for every config. The default A/B/C baseline rankings are also pooled to provide training judgments outside D's top ranks. Record the actual index UUID, count, model revision, gazetteer metadata and Git revision. Training CSVs reveal article/query text without scores, ranks or variant. Human approval and application of the selected parameters to ranking.py are required before the real evaluation pool. The example tuning record remains an incomplete template.

**Difficult references:** GRID comprehension, rank_tuple's scoped patch.multiple, pool_pairs sorting/deduplication by query and numeric ID, load_run fingerprint comparison, import_grades immutable fields vs editable grades/annotator/reviewer/notes, measure's max with stable first-grid tie.

**Questions:**

1. **Why only separate training tuples?** Choosing parameters to maximize the final test judgments would bias the evaluation.
2. **Why collect D candidates once for 36 configurations?** The changing weights and Gaussian scales affect reranking; independent candidate streams and their caps stay fixed.
3. **Why include baseline A/B/C in training pooling?** Their top ranks can add relevant articles not retrieved in any D configuration's top 20.
4. **Why use patch.multiple?** It provides temporary scoped overrides in the standalone training workflow and restores the active ranking parameters on exit.
5. **What is the objective?** Mean training nDCG@10 across T1–T4 with the shared graded rule.
6. **What if two grid entries tie?** Select the first maximum in the fixed order.
7. **Does score automatically update the app?** No. It emits a proposal for review and explicit parameter freezing in the repository.
8. **Why retain run ID and metadata?** Prevent mixing labels/configurations from a different query set, index or ranking run.

## SCRUMIR-23 — Retrieval metrics and evaluation harness

**Purpose:** fairly compare A–D for the same fixed 15 test queries at defined evaluation depths using actual shared human relevance grades.

**Inputs and outputs:** query file including Q1–Q5, disjoint training tuples, ranking parameters and measured tuning record, frozen results for variants, and complete 0/1/2 grades for one deduplicated pool per query. Output report.json includes per-query scores, macro means over queries, D-minus-A, and Q1–Q5 examples.

| Function | File | Purpose | Inputs | Outputs | Called by |
| --- | --- | --- | --- | --- | --- |
| validate_query_sets, validate_tuning_record | evaluation/retrieval_eval.py | Verify fixed tuples and frozen settings | Queries/training/record/parameters | Success or validation failure | create_run, validate_run, CLI |
| retrieve_rankings, _rank_ids | same | Retrieve 100 independent results and verify ordered IDs | Queries, search_fn/results | Saved variant results/IDs | create_run, build_pool, evaluate_run |
| build_pool | same | Union per-query top 20 across A–D | Queries and saved rankings | Query/article pairs with provenance | validate_run |
| create_run, validate_run | same | Freeze and verify rankings and parameters | Queries/training/metadata/tuning or run | Hashed run or reconstructed pool | CLI and distributor |
| judgment_rows, write_judgments, load_judgments | same | Export blind rows and read complete grades | Run/pool/articles or CSV paths | Rows/CSV/grade map | generate_pool, training/distribution, score_pool |
| generate_pool, score_pool | same | Two separate CLI phases | Run directory and CLI args | Ranking/pool/CSV or score report | main |
| evaluate_run | same | Compare all variants with shared labels | Frozen run, judgments | Report dict | score_pool |
| precision_at_10 | evaluation/retrieval_metrics.py | Binary relevance among first 10 | Ordered IDs, grade map | Count / 10 | evaluate_run |
| average_precision_at_100, mean_average_precision_at_100 | same | AP and mean over all queries | Ranked IDs and pool grades | AP/MAP values | evaluate_run |
| _dcg, ndcg_at_10 | same | Graded relevance with discount | Grades or ranking/labels | DCG/nDCG | evaluate_run, training.measure |

**Execution flow:** validate disjoint tuple sets and measured tuning record → retrieve and save top 100 independently for each variant → pool and deduplicate each query's top 20 → create blind full-source judgment CSV → human assign grades → import complete grades tied to the original run → evaluate each saved list → write report.

**Libraries:** json and hashlib canonical fingerprints; csv handles blind judgments, pathlib locates artifacts; subprocess records Git revision; unicodedata normalizes tuples when checking duplicate/overlap. math.log2 computes discounted gain. Core metric functions use Python arithmetic.

**Design decisions:**

- P@10: count binary relevant grade ≥1 among first 10; always divide by 10, so missing ranks contribute zero.
- AP@100: at each relevant rank up to 100 sum precision at that rank, divide by all binary relevant articles in the judged pool. MAP@100 averages AP over all 15 queries, including empty A/B results on Q5.
- nDCG@10: preserve grade 0/1/2; gains are 0/1/3; use gain/log2(rank+1); divide by ideal DCG of best ten pooled grades. If ideal DCG is zero, return zero.
- Outside-pool unjudged IDs are treated as zero for ranking metrics, but a blank label inside the required judged pool is unfinished and prevents reporting. This makes results pool-dependent, which the report must disclose.
- The run fingerprint protects saved results, metadata and configuration. A preview can test retrieval but does not create judgeable evaluation rows or final metrics. The report always uses saved rankings instead of rerunning approximate kNN.

**Worked synthetic example:** assume the graded pool has A=2, B=1, C=2, and other documents=0. A ranking of [B, irrelevant, A] has two relevant results. P@10=2/10=0.2. AP@100=(1/1+2/3)/3≈0.556 because C is a relevant pool document that was missed. Retrieved DCG is 1/log2(2)+0/log2(3)+3/log2(4)=2.5. Ideal DCG is 3/log2(2)+3/log2(3)+1/log2(4)≈5.393, hence nDCG≈0.464. These calculations are illustrative grades, not project measurements.

**Difficult references:** _canonical_tuple for exact normalized overlap checks; _rank_ids enforces complete top-100 depth; build_pool keyed by article ID within each query; _fingerprint sorts JSON keys; _require_complete prevents missing/unknown judgments; evaluate_run computes each variant using the same grade map; _dcg exponent/log and ideal DCG.

**Questions:**

1. **Why pool top 20 but evaluate top 100?** The handout limits manual judging effort to top-20 union; the team approved ranking evaluation at depth 100, disclosing that scores are pool-dependent.
2. **Why grade 1 and 2 as binary relevant for P/MAP?** The agreed binary policy counts partially and fully relevant articles, while nDCG retains their distinct grades.
3. **Why divide P@10 by ten for a short list?** Missing retrieval positions count as nonrelevant, preserving the same denominator across variants.
4. **What is AP's denominator?** Total relevant articles in the query's judged pool, including those that this ranking failed to retrieve.
5. **Why discount later ranks for nDCG?** Users value relevant articles near the top more than equally relevant articles further down.
6. **What does IDCG represent?** The best possible ranked order from pooled graded relevance labels.
7. **Can we treat a blank judgment as grade zero?** No. Blank means incomplete human work; require complete pool labels before scoring.
8. **Why keep a run fingerprint?** A label must correspond to the exact query/article/parameter/metadata run, not a different candidate list.
9. **How is Q5 handled for A/B?** Empty ranking and zero P/AP/nDCG. Include it in the mean of all 15 test queries.
10. **Why not report integration preview numbers as effectiveness?** They are retrieved candidates without actual human grades or frozen tuning.

## SCRUMIR-24 — Relevance judgment coordination

**Purpose:** assign the entire frozen evaluation pool to Ali while preserving one common set of grades for all A–D variants.

**Inputs and outputs:** an unmodified evaluation-run rankings.json, pool.json and blank judgments.csv. All validated rows are saved in assignments/Ali.csv. Baraa reviews ambiguous or disputed cases, and the completed adjudicated CSV is passed to the scorer. Human reviewers settle disagreements outside the code.

| Function | File | Purpose | Inputs | Outputs | Called by |
| --- | --- | --- | --- | --- | --- |
| validated_rows | evaluation/distribute_judgments.py | Verify frozen run, query sets, tuning record and original rows | Run directory | Verified blank rows | distribute |
| distribute | same | Assign complete pool and protect existing files | Run directory | Ali.csv and assigned count | main |
| main | same | Command-line interface | --run-dir | Terminal counts/errors | Module CLI |
| load_judgments | evaluation/retrieval_eval.py | Merge nonoverlapping completed grades | Paths, pool, run ID | Query/article grade map | score_pool |

**Execution flow:** verify run fingerprint and exact query/tuning parameters → reconstruct expected rows from raw corpus → compare original blank CSV → create fresh assignments directory → assign every row to Ali → annotate with shared rubric → Baraa reviews flagged cases and a spot check → adjudicate disagreements → score the completed final file.

**Libraries:** pathlib confines distribution to the evaluation run directory; CSV reading and writing preserve the defined columns; common functions in retrieval_eval verify the frozen pool and write exclusive files.

**Design decisions:** a single pooled grade applies to a query/article pair regardless of which variant retrieved it. The blank CSV includes full source article text and the tuple but hides scores/rank/variant. Run and original fields are checked before distribution. Rows retain their query and numeric article ID ordering in the sole assignment. The script cannot certify genuine human review or resolve judgments automatically. Report actual review coverage and single-annotator limitations.

**Difficult references:** validated_rows compares current fixed query sets and proposed tuning record against the frozen run; expected rows rebuilt with judgment_rows; directory resolve/parent check; full-row assignment; exclusive file creation.

**Questions:**

1. **Why use one shared frozen pool across variants?** The same query/article needs one shared grade for a fair comparison.
2. **Why hide rank and score?** Reduce bias toward a favored retrieval variant or its confidence.
3. **Who labels each dataset?** Baraa judges the training pool, Ali judges the final pool, and Basel annotates the temporal sample and reviews the evaluation queries. Independent reviewers check uncertain cases and a representative subset.
4. **Why refuse an already-existing assignments directory?** It might contain human work; recreating it could overwrite grades.
5. **What are the three grades?** 0 irrelevant, 1 partly relevant, 2 fully relevant to all supplied components.
6. **What about disputed judgments?** Use the shared rubric and a second reviewer to record the final agreed grade before scoring.
7. **Why cannot the code calculate three failed-query analyses automatically?** It can expose rankings and metrics; humans must interpret the article evidence and explain failure causes.

## Supporting code — Windows development launcher

**Purpose:** give the team a one-command local demo environment while protecting existing processes and the populated index.

**Inputs and outputs:** optional port, timeout and NoBrowser flag for start.ps1, optional StopDocker for stop.ps1. The launcher reads the existing .venv and local assets, starts or reuses Docker Compose and FastAPI, records PID/time/path/port in an ignored state file, prints URLs and opens the browser.

| Function | File | Purpose | Inputs | Outputs | Called by |
| --- | --- | --- | --- | --- | --- |
| Enter-LauncherLock, Exit-LauncherLock | scripts/launcher-common.ps1 | Serialize lifecycle actions | Lock path / handle | Exclusive handle / released lock | Both scripts |
| Find-Docker, Assert-LocalDocker | same | Discover CLI/Desktop and check local context | PATH, install paths/context | Paths or error | start/stop Docker |
| Invoke-LauncherCommand, Invoke-Docker | same | Run bounded external commands | Executable/args/timeout | Exit/output/error or success text | Docker and shutdown helpers |
| Test-PortInUse, Read-LauncherState, Get-OwnedProcess | same | Check listeners and ownership | Port or state | Listener status or verified process | start/stop |
| Stop-OwnedProcess | same | Stop only recorded process tree | State | Shutdown and state cleanup | stop.ps1, start failure/cancellation |
| Assert-PythonEnvironment | scripts/start.ps1 | Check pinned Python and local assets | Project .venv/requirements/cache | Verification or error | start script |
| Test-DockerEngine, Assert-ElasticsearchPort, Start-Elasticsearch | same | Verify engine, start ES and wait for readiness | CLI, timeout/local settings | Healthy populated index or error | start script |
| Confirm-Application | same | Verify app and four live services | Tracked process, base URL | Ready or error | start script |
| top-level startup/shutdown | scripts/start.ps1, scripts/stop.ps1 | Own lifecycle | Script options | Running app or safe shutdown | User |

**Execution flow:** resolve repo from PSScriptRoot → exclusive lock → check state/port → Python/model/gazetteer preflight → start Docker engine if necessary → Compose up without recreation → verify version, health and 21,578 count → launch or reuse FastAPI → request page and four services → open browser. Shutdown verifies recorded process identity, terminates that tree only, removes state, and optionally stops Compose while keeping the volume.

**Libraries/tools:** PowerShell for automation; .NET ProcessStartInfo and async output reading with timeouts; .NET FileStream lock, network listener discovery and TcpListener for available port selection; Docker CLI; Python metadata/pip check/hashlib for preflight; Windows taskkill for owned Python redirector plus actual worker.

**Design decisions:** Docker remains independent of the launcher. Paths work from another folder, including spaces. Check actual engine/server/API readiness instead of relying on process existence. Use the same existing FastAPI static mount for the UI and API, no extra HTTP server. Default port 8000 or an automatically selected available loopback port if occupied; explicit occupied port is rejected. Start uses local environment overrides only for the spawned process, with model offline mode. Index rebuilding is a separate explicit command.

**Difficult references:** File.Open with FileShare.None; Find-Docker standard per-user path; Invoke-LauncherCommand redirected output/timeout; Get-OwnedProcess validates PID, start ticks and executable; Stop-OwnedProcess uses validated taskkill /T /F; Confirm-Application real HTTP checks; final cleanup on unsuccessful startup.

**Questions:**

1. **Why check both engine and ES health?** Docker GUI existence does not prove its engine is usable, and an ES container process may still be starting.
2. **Why is the index never rebuilt by the launcher?** The demo uses the existing populated index; rebuild is expensive and intentionally replaces it.
3. **Why track start time and path along with PID?** Windows can reuse a PID for a different process. The identity checks prevent stopping an unrelated one.
4. **Why stop a process tree?** Windows venv Python can be a redirector with a child Uvicorn process.
5. **Why one application port?** FastAPI serves the static page and APIs together, so relative requests work without cross-origin configuration.
6. **What if 8000 is occupied?** With no explicit port, select an available loopback port. Preserve the existing process; an explicitly requested conflicting port fails clearly.
7. **What does -StopDocker do?** Stop the project's Elasticsearch service while retaining its data volume and Docker Desktop.
8. **Why check real endpoints before declaring ready?** A listening process alone does not establish that the API can read the index and serve the frontend.

## SCRUMIR-25/26/27 — Tests, evidence and oral demonstration

**Purpose:** verify the course contracts, integrate modules safely and turn real measurements into a defensible report and demo.

**Inputs and outputs:** source files, small fixtures, mocked backend/model responses and an actual populated local Elasticsearch instance with the expected cached models. Tests produce pass/fail assertions and evidence; report and presentation use real outputs and reviewed judgments.

| Test class or function | File | Purpose | Inputs | Outputs | Called by |
| --- | --- | --- | --- | --- | --- |
| FullCollectionTests, MalformedInputTests | tests/test_reuters_parser.py | Parser corpus and malformed cases | Real SGML/small fixtures | Assertions | unittest discovery |
| ContractTests, PointTests, RangeTests, FalsePositiveTests, QueryTests | tests/test_temporal.py | Time rules, ranges and invalid cases | Reference dates/phrases | Assertions | unittest |
| AmbiguityTests, CacheTests, ArticleTests, ExtractionTests | tests/test_geographical.py | Geocoder/NLP context/cache tests | Real gazetteer/model and fixtures | Assertions | unittest |
| EmbeddingTests, RealEmbeddingTests | tests/test_embeddings.py | Shared preprocessing, batches and real inference | Stub/actual model | Assertions | unittest |
| MappingTests, SelectionTests, LocalIntegrationTests | tests/test_mapping.py, test_geopoint.py, test_indexer.py | Explicit mapping, fallbacks and disposable rerun | Fixtures + isolated ES index | Assertions | unittest |
| AutocompleteTests, QueryAnalyzerIntegrationTests | tests/test_autocomplete.py, test_query_analyzer.py | Required autocomplete and query tuples | Controlled/real services | Assertions | unittest |
| RetrievalTests, HybridTests, LiveHybridTests | tests/test_retrieval.py, test_hybrid_ranking.py | Signal isolation, scoring and ties | Mock/isolated Elasticsearch | Assertions | unittest |
| DisposableTests, PlaceIdentityTests, ReutersTests | tests/test_analytics.py | Distinct parents, identity, days, comparisons | Disposable/full index | Assertions | unittest |
| ApiTests, LiveApiTests, FrontendTests | tests/test_api.py, test_frontend.py | Endpoint schemas/errors and served assets | TestClient/mock/real backend | Assertions | unittest |
| Delayed search-response cases | tests/test_frontend_requests.js | Preserve Clear/empty/current-response behavior | Minimal VM DOM and delayed mock | Assertions | Node built-in test runner |
| CountryMetrics, TemporalMetrics, MetricTests | tests/test_extraction_eval.py, test_retrieval_eval.py | Hand-worked metric examples | Synthetic grades/spans | Numeric assertions | unittest |
| QueryAndPoolTests, JudgmentAndReportTests, DistributionTests, TrainingTests | tests/test_retrieval_eval.py, test_distribute_judgments.py, test_training_tuning.py | Freeze, pool, grade, split and tuning safeguards | Synthetic run/CSV fixtures | Assertions | unittest |
| LiveEvaluationTests, RealEmbeddingRetrievalTests, LiveRetrievalTests | tests/test_retrieval_eval.py, test_retrieval.py | Opt-in live ranking/evaluation/inference | Real ES and/or MiniLM | Assertions | unittest |

**Execution flow:** verify unit and mocked contracts → execute actual models and disposable index tests → verify full Reuters index/service examples → preserve integration evidence → reciprocal review and walkthrough → report measured extraction and retrieval effectiveness → slides and live demo.

**Libraries:** unittest and unittest.mock exercise the same public behavior with controlled dependencies. FastAPI TestClient calls the routes without launching a separate network server. Elasticsearch integration tests isolate temporary indexes and clean them up. Node's built-in assert, test and vm run the actual frontend script with a minimal DOM fixture and delayed responses.

**Design decisions:** test fixtures are illustrative and synthetic, not measured retrieval judgments. Full-index and model checks establish real integration beyond mocks. Use environment flags IR_TEST_REAL_EMBEDDINGS, IR_TEST_REAL_RETRIEVAL, IR_TEST_REAL_API and IR_TEST_REAL_EVAL with value 1 for opt-in live checks, HF_HUB_OFFLINE=1 when caches are ready. Some standard tests also require live local ES/model data. Never rebuild the real index just to run a test. The documentation task leaves test assertions unchanged.

**Difficult references:** tests/test_indexer.py disposable UUID indexes and control doc; tests/test_hybrid_ranking.py checks candidate unions, Gaussian calculations and missing fields; tests/test_retrieval_eval.py verifies hand-worked examples, corrupted run IDs and incomplete pools; tests/test_frontend_requests.js constructs controlled promises for delayed replies. [Indexing results](indexing-results.md), [analytics results](analytics-results.md), [analyzer evidence](analyze-results.json), and [integration review](integration-review.md) retain measured evidence.

**Discussion preparation:**

1. **Why do mocked and real tests both matter?** Controlled fixtures isolate logic and error cases. Actual ES, spaCy and MiniLM tests catch integration behavior that a fake cannot verify.
2. **Why use a disposable index?** Validate rebuild, mapping and search safely without replacing the real corpus or altering unrelated data.
3. **What is a regression test?** A reproducible assertion that fails for a previous defect, such as delayed search responses repopulating cleared results.
4. **What is evidence of the full index?** The recorded rebuild summary and independent scan agree on 21,578 IDs, zero failed writes, and field coverage.
5. **What is evidence of retrieval correctness?** Variant-isolation/scoring tests plus actual Q1–Q5 A–D outputs. Effectiveness additionally needs human grades and measured metrics.
6. **Can the lecturer select code belonging to another student?** Yes. All three should explain document and query flows, known approximations, model choice and metric calculations.
7. **What should we cite in the report?** Reuters data, GeoNames snapshot/attribution, spaCy, MiniLM model revision, Elasticsearch and other libraries, Natural Earth map data, and AI assistance. Give measured results and contributions.
8. **What still requires team participation?** Reciprocal review, the complete manual training/temporal/retrieval judgments, actual evaluation, report and rehearsed demo.

**Documentation branch verification:** the full Python suite ran with all four live-test flags enabled, passing 220 tests without skips in 136.716 seconds. Node's frontend regression suite passed three tests. Syntax checks passed for Python, JavaScript (including the inline annotation script) and all three PowerShell scripts. The Reuters index still contained 21,578 documents afterward.

## Observed issues and limits to discuss (recorded without changing implementation)

- The documented starting weights and scales are experimental. The 19 December 2026 check found no final tuning record at evaluation/tuning_record.json and zero reviewed temporal entries out of 51 (50 sampled articles plus the handout example). Inspect current human artifacts before claiming final evaluation.
- The recorded country results report both text-only and text-plus-dateline comparisons. The primary text-plus-dateline micro F1 is 0.8846; text-only is 0.5875 in the saved sample. As the handout and contract discuss title/body extraction and the dateline as context, report the distinction explicitly and agree with the team which measure constitutes the primary extraction result.
- The indexer test evidence uses a specific GeoNames snapshot and the integration review used a later snapshot with the same observed document/coverage totals. Share an identical snapshot for the final evaluation; do not assume every geographic count is invariant across versions.
- Approximate kNN can change a candidate near the cutoff between individual requests. The documented Q2-B count differed by one with stable top-ten results. Score the exact frozen run/pool.
- The frontend accepts reference_date for search while the current public analytics tuple excludes this parameter. Relative expressions with a custom reference date can therefore have different search and analytics anchors. This is a contract/interface consideration for the team if changing the UI.
- Code observation: the timeline failure branch clears lastBuckets and redraws the empty chart, but it does not explicitly clear the previous timeline table. A browser transition from successful analytics to a failure should be checked if the table is shown. No fix is included here.

## Last-minute study order

1. Trace article 1 from parse_reuters to indexer._documents and the stored fields.
2. Explain _scan/_extend and geocode_place with the handout's time/place ambiguity examples.
3. Explain title analysis versus document_text/embedding and the geopoint fallback.
4. Trace Q1 and Q5 through post_search, analyze_query, active_signals, collect_candidates and rank_candidates.
5. Explain the three mathematical normalizations, Gaussian scale, missing signals and final ordering with a hand-calculated example.
6. Trace map and timeline filters and their response rendering separately from soft ranking.
7. Explain sampling, human labels, training versus held-out evaluation, top-20 pooling and the metric example.
8. Rehearse the start/stop commands, required examples, known limitations and each teammate's contribution. Have the exact measured evidence available during the oral discussion.



