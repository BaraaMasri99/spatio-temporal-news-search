# Browser demo

This branch holds the live demo of [Spatio-Temporal News Search](https://github.com/BaraaMasri99/spatio-temporal-news-search):
<https://baraamasri99.github.io/spatio-temporal-news-search/>

The full project (Elasticsearch, FastAPI, spaCy) is on the `main` branch. The demo has no server.
The browser downloads a small copy of the index and runs the same ranking in a web worker.

| Path | What it is |
| --- | --- |
| `index.html`, `app.js`, `style.css` | The page of the full project. `app.js` is unchanged. |
| `demo.js` | Sends the four API calls of the page to the worker instead of FastAPI. |
| `engine/` | JavaScript port of the query dates, places, BM25, ranking, autocomplete, map and timeline. |
| `data/` | Made from the real index by `tools/build_data.py`: words, vectors (rounded to 8 bits), dates, places and texts. |
| `vendor/` | [Transformers.js](https://github.com/huggingface/transformers.js) 2.17.2 and the ONNX copy of all-MiniLM-L6-v2 (both Apache 2.0). |
| `tools/` | The data builder, and checks that compare the demo with the real Python code and Elasticsearch. |

**Differences from the full version:** the vectors and the query model are rounded to 8 bits, and the demo
compares the query with every article, while Elasticsearch uses an approximate search. Scores can differ a little.

To rebuild the data, copy this branch to a folder named `demo` in a checkout of `main`, build the index
as the main README explains, and run `python demo/tools/build_data.py`.

Place data: [GeoNames](https://www.geonames.org/), [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).
