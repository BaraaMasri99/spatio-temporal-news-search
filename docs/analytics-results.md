# SCRUMIR-19 measurements

Elasticsearch 8.19.26, one primary shard, 21,578 articles. The [map fixture](../tests/fixtures/analytics_map.json)
and [timeline fixture](../tests/fixtures/analytics_timeline.json) contain
the complete unfiltered requests and responses. The scan used for verification
counted sets of surface names and sets of Reuters labels per article,
and grouped publication timestamps by their first ten characters.
It matched both top tens and every daily bucket.

## Most frequently mentioned names

| Surface name | Articles | Latitude | Longitude |
| --- | ---: | ---: | ---: |
| U.S. | 3,309 | 39.7600 | -98.5000 |
| Japan | 1,154 | 35.6854 | 139.7531 |
| United States | 736 | 39.7600 | -98.5000 |
| London | 614 | 51.5085 | -0.1257 |
| New York | 574 | 40.7143 | -74.0060 |
| Canada | 559 | 60.1087 | -113.6426 |
| Washington | 510 | 38.9190 | -77.1573 |
| U.K. | 484 | 54.7584 | -2.6953 |
| West Germany | 449 | 50.5000 | 8.5000 |
| Brazil | 419 | -10.0000 | -55.0000 |

Coordinates are rounded for display. The marker averages mention coordinates.
For example, different interpretations of Washington can shift its center.
An article mentioning both U.S. and United States contributes once to each
name. Adding those counts would double-count some articles.

## Reuters PLACES comparison

The first count is a root-level terms aggregation on `places`. The second
counts each non-null extracted country once per article, using
`evaluation.extraction_eval.reuters_code` on `georeferences.country` before
deduplication. This includes countries implied by cities. It excludes
dateline-only evidence and representative geopoints. It is a full-index
description, separate from the SCRUMIR-22 held-out evaluation.

| Reuters label | Articles with label | Articles with extracted country |
| --- | ---: | ---: |
| usa | 12,541 | 6,009 |
| uk | 1,485 | 1,416 |
| japan | 1,136 | 1,350 |
| canada | 1,104 | 791 |
| west-germany | 567 | 623 |
| france | 468 | 585 |
| brazil | 332 | 439 |
| australia | 270 | 278 |
| china | 223 | 285 |
| ussr | 216 | 306 |

Reuters labels describe editorial relevance. A story may concern a country
without naming it, or mention countries that are incidental. For example,
London is a city, so its 614 articles cannot be compared directly with
the 1,485 articles labeled uk. The normalized comparison gives 1,416
articles with at least one extracted UK location. Counts alone do not
measure overlap, precision or recall.

## Filters and timeline

Each successful response contained 237 days. Independent source checks
verified the geographic filters and daily totals. The unfiltered
timeline starts with 229 on February 26 and ends with 852 on October 20.
There are 179 zero days. The largest publication count was 1,531 on April 7.

| Input | Articles | Nonempty days | Map entries | Leading name (articles) |
| --- | ---: | ---: | ---: | --- |
| Empty tuple | 21,578 | 58 | 10 | U.S. (3,309) |
| Text cocoa | 129 | 34 | 10 | London (34) |
| Time April 1987 | 5,661 | 19 | 10 | U.S. (909) |
| Place Tokyo | 416 | 52 | 10 | Tokyo (415) |
| Q1 | 1 | 1 | 5 | Argentina (1) |
| Q2 | 6 | 5 | 10 | Gulf (6) |
| Q5 | 2 | 1 | 7 | London (2) |
| Text cocoa, place nowhereville | 129 | 34 | 10 | London (34) |

### Validating geographic identity

The previous representative-point radius matched 0, 5 and 7 articles for
Q1, Q2 and Q5 respectively. To verify the replacement, we retrieved candidates
without the geographic filter, compared their original nested coordinates
and country labels in Python, then checked the matching ID sets, all 237
daily counts and distinct-parent rankings. The results below agreed exactly.
Both services returned empty warning lists for each query. Maps show every
name mentioned by matching articles. Unlisted days had zero articles.

- **Q1, February 1–28, 1987.** Brazil resolves to GeoNames 3469034
  (PCLI, Federative Republic of Brazil, -10, -55). The nested term
  `georeferences.country = brazil` matched article 1 through Bahia.
  February 26 had one article. Argentina, Bahia, New York, U.S. and Uruguay
  each had one. The article's Reuters labels played no role.
- **Q2, March 25–31, 1987.** Persian Gulf resolves through the geocoder's
  region table to (27, 51), country null. GeoNames GULF records 235616
  and 6915989 share this point. We use the project's countryless region
  resolution. IDs 9208, 9718, 9801, 10487, 10669 and 11149 all contained
  Gulf there. ID 10487 also contained lowercase gulf. March 25, 27, 29
  and 30 had one article each and March 26 had two. The map returned Gulf
  (6), Iran (4), U.S. (3), Hormuz, Iraq, Kuwait, Kuwaiti and United States
  (2 each), Abu Dhabi and Alabama (1 each). Arabian Gulf and Mideast Gulf
  use the same point. U.S. Gulf resolves separately to (28.5, -91).
  There are no region boundaries in the extract. The short form Gulf
  inherits the geocoder's interpretation.
- **Q5, June 15, 1987.** London resolves to GeoNames 2643743 (PPLC,
  51.50853, -0.12574, united kingdom). IDs 18397 and 18415 each mentioned
  London at this point. June 15 had two articles. London had two and
  Chicago, Ivory Coast, New York, U.S., West Africa and south west had one each.

All place filters use a `nested` query on `georeferences` with scoring disabled.
The adapter uses the analyzer's selected coordinates to identify matching
gazetteer candidates or a fixed alias, reusing the geocoder's historical
labels. It relies on internal geocoder helpers because the public analyzer
omits feature metadata. Unsupported or conflicting match modes generate a
warning. A country label on a city does not make it a country query.

Point queries use `geo_bounding_box` on `georeferences.location` with
±360/2³² degrees on each axis (about 0.000000084°, one longitude encoding
step, also covering latitude quantization). The same nested object must
match a country term or, for a null country, lack an indexed country value.
This compensates for encoding precision only. IDs are absent from the index.
Tokyo city and prefecture share a point and country, so this representation
cannot separate them. London, Ontario resolves to (42.98339, -81.23304,
canada) and was excluded in the controlled UK test.

The partial request retained `["Unresolved place: nowhereville"]`. The
place-only request raised `UnresolvedFilters` with the same warning and
message `No supplied analytics filter could be resolved`. This is the
expected HTTP 422 handoff. No HTTP endpoint was invoked.

## Reproduce from PowerShell

Run from the repository root with the virtual environment active. This
prints complete responses, including zero-count days, and the separate
label comparison. A temporary lookup cache keeps local predictions intact.

```powershell
@'
import json, tempfile
from pathlib import Path
from collections import Counter
from elasticsearch import Elasticsearch, helpers
from evaluation.extraction_eval import reuters_code
from src.extraction import geocoder
from src.analytics._filters import UnresolvedFilters, build_filters
from src.analytics.georeferences import top_georeferences_with_warnings, top_reuters_places
from src.analytics.timeline import daily_counts_with_warnings

queries = [
    {}, {"text": "cocoa"}, {"time": "April 1987"}, {"place": "Tokyo"},
    {"text": "cocoa harvest", "time": "February 1987", "place": "Brazil"},
    {"text": "oil prices OPEC", "time": "last week of March 1987", "place": "Persian Gulf"},
    {"text": "", "time": "15 June 1987", "place": "London"},
    {"text": "cocoa", "place": "nowhereville"}, {"place": "nowhereville"},
]
with tempfile.TemporaryDirectory() as tmp:
    geocoder.LOOKUP_CACHE = Path(tmp) / "cache.jsonl"
    for query in queries:
        print(query)
        try:
            print(json.dumps(build_filters(query)[0]))
            print(json.dumps(top_georeferences_with_warnings(query)))
            timeline = daily_counts_with_warnings(query)
            print(json.dumps(timeline), sum(b["count"] for b in timeline["buckets"]))
        except UnresolvedFilters as exc:
            print(str(exc), exc.warnings)

countries = Counter()
with Elasticsearch("http://127.0.0.1:9200") as client:
    for hit in helpers.scan(client, index="reuters21578", query={"_source": ["georeferences.country"]}):
        refs = hit["_source"].get("georeferences", [])
        countries.update({reuters_code(r["country"]) for r in refs if r.get("country")})
for row in top_reuters_places():
    print(row, countries[row["label"]])
'@ | python -
```
