"""Read-only Reuters title suggestions for the autocomplete API."""

import os

from dotenv import load_dotenv
from elasticsearch import Elasticsearch


def autocomplete(prefix: str) -> list[str]:
    """Match all word prefixes, retrying with typo tolerance only on a miss."""
    prefix = prefix.strip()
    if len(prefix) < 3:
        return []

    load_dotenv()
    with Elasticsearch(os.environ["ELASTICSEARCH_URL"], request_timeout=5, max_retries=0) as client:
        for fuzzy in (False, True):
            match = {"query": prefix, "operator": "and"}
            if fuzzy:
                # Retry only after a prefix miss. Transpositions handle "cocao".
                match.update(fuzziness="AUTO", prefix_length=1, fuzzy_transpositions=True)

            result = client.search(
                index="reuters21578",
                query={"match": {"title.autocomplete": match}},
                collapse={"field": "title.keyword"},
                sort=["_score", {"title.keyword": "asc"}],
                source_includes=["title"],
                size=10,
                track_total_hits=False,
                allow_partial_search_results=False,
            )
            if result.get("timed_out"):
                raise TimeoutError("Elasticsearch title search timed out")

            # Collapse handles duplicates before the limit. Keep original display text.
            titles = []
            for hit in result["hits"]["hits"]:
                title = hit["_source"]["title"]
                if title.strip() and title not in titles:
                    titles.append(title)
            if titles:
                return titles[:10]
    return []
