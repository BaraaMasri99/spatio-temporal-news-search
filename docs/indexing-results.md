# SCRUMIR-14 full rebuild evidence

One local run on Windows, Python 3.11.9 and Docker Elasticsearch 8.19.26.
Use the [README rebuild commands](../README.md#rebuild-the-reuters-index-scrumir-14)
and compare the resulting `data/processed/indexing/summary.json` and live counts.
Inputs were Reuters-21578 Distribution 1.0, spaCy en_core_web_lg 3.8.0,
GeoNames snapshot 2026-12-16 (220,783 rows) and all-MiniLM-L6-v2 revision
`1110a243fdf4706b3f48f1d95db1a4f5529b4d41`. Gazetteer SHA256
`db4ede16b163e1150df3ca1806c75d0648b338183e60409bd1468bfc503a5aba`.

| Measurement | Result |
| --- | ---: |
| SGML files | 22 |
| Parsed articles / unique IDs | 21,578 / 21,578 |
| NORM / BRIEF / UNPROC | 19,043 / 1,798 / 737 |
| Missing title / body / dateline | 737 / 1,799 / 2,536 |
| Missing date / ID | 0 / 0 |
| Bulk batches | 21 × 1,000 + 578 |
| Successful writes / failed items | 21,578 / 0 |
| Refreshed Elasticsearch count | 21,578 |
| Dateline / body / first country | 18,729 / 435 / 484 |
| With / without geopoint | 19,648 / 1,930 |
| Additional body NER passes | 1,050 |
| With / without vector | 21,577 / 1 |
| Truncated inputs | 3,933 |
| Wall time including preflight | 1,154.37 seconds |

The body pass count follows SCRUMIR-13's condition of a nonblank body
and no resolved dateline. Its time was not measured separately. Missing
fields did not cause rejections. The parser substituted midnight for the
malformed time on article 17192. Article 12793 had empty title and body,
so its vector field was omitted.

## Independent checks

The index was green. A scan of all IDs matched every Elasticsearch `_id`
to its stored string `id` and the complete set to `parse_reuters`.
Elasticsearch term counts on `geopoint_source` and existence counts for
`geopoint` and `content_vector` agreed with the pipeline. Nested queries
returned authors, georeferences and temporal expressions. Article 1 had
the February 16–22 range and Salvador coordinates (-12.97563, -38.49096).
Vectors for IDs 1, 10001 and 21578 each had 384 finite values and nonzero norm.

To repeat the count checks without rebuilding, use this PowerShell snippet.

```powershell
$base = 'http://127.0.0.1:9200/reuters21578'
(Invoke-RestMethod "$base/_count").count
foreach ($source in 'dateline','body','places_centroid') {
    (Invoke-RestMethod "$base/_count?q=geopoint_source:$source").count
}
foreach ($field in 'geopoint','content_vector') {
    (Invoke-RestMethod "$base/_count?q=_exists_:$field").count
}
```

The real integration test recreated its own temporary index and indexed
three articles twice. Both passes returned three documents. A separate
control document retained its contents and version 1. A deliberate unknown
field returned HTTP item status 400 and the temporary count remained three.
The full collection was built once.
