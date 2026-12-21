"""Read-only Elasticsearch check. Run from the repository root.
client is a Python object that allows our application to communicate with the Elasticsearch server
"""

import os
import sys

from dotenv import load_dotenv
from elasticsearch import ApiError, Elasticsearch, TransportError

EXPECTED_VERSION = "8.19.26"


def main() -> int:
    """
    Check the configured local Elasticsearch version and cluster readiness using read-only
    requests; return a shell exit code.
    """
    load_dotenv()
    url = os.getenv("ELASTICSEARCH_URL")
    if not url:
        print("FAIL - Set ELASTICSEARCH_URL or copy .env.example to .env.", file=sys.stderr)
        return 1

    try:
        with Elasticsearch(url, request_timeout=10, max_retries=0) as client:
            version = client.info()["version"]["number"]
            if version != EXPECTED_VERSION:
                print(f"FAIL - Expected {EXPECTED_VERSION}, got {version}.", file=sys.stderr)
                return 1
            health = client.cluster.health(wait_for_status="yellow", timeout="5s")
    except (ApiError, TransportError, ValueError) as exc:
        print(f"FAIL - Elasticsearch request failed ({exc}). Check docker compose ps.", file=sys.stderr)
        return 1

    status = health["status"]
    if health["timed_out"] or status not in ("green", "yellow"):
        print(f"FAIL - Cluster is not ready (status {status}).", file=sys.stderr)
        return 1
    print(f"PASS - Elasticsearch {version} reachable, cluster health {status}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
