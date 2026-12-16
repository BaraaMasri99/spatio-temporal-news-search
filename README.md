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
