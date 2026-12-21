"""Retrieval metrics using the shared graded relevance judgments."""

from math import log2


def validate_grades(judgments: dict[str, int]) -> None:
    """Check that article IDs are nonempty strings and grades are 0, 1 or 2."""
    if any(not isinstance(article_id, str) or not article_id for article_id in judgments):
        raise ValueError("Judged article IDs must be nonempty strings")
    if any(type(grade) is not int or grade not in (0, 1, 2) for grade in judgments.values()):
        raise ValueError("Relevance grades must be integers 0, 1 or 2")


def validate_ranks(ranked_ids: list[str]) -> None:
    """Check that article IDs are valid and each ID occurs only once."""
    if any(not isinstance(article_id, str) or not article_id for article_id in ranked_ids):
        raise ValueError("Ranked article IDs must be nonempty strings")
    if len(set(ranked_ids)) != len(ranked_ids):
        raise ValueError("Duplicate article ID within a ranking")


def precision_at_10(ranked_ids: list[str], judgments: dict[str, int]) -> float:
    """Count relevant articles in the top 10 and divide by 10."""
    validate_ranks(ranked_ids)
    validate_grades(judgments)
    # Count grades 1 and 2 in the first ten results; missing grades count as zero.
    return sum(judgments.get(article_id, 0) >= 1 for article_id in ranked_ids[:10]) / 10


def average_precision_at_100(ranked_ids: list[str], judgments: dict[str, int]) -> float:
    """Add precision at each relevant rank up to 100 and divide by relevant articles in the pool."""
    validate_ranks(ranked_ids)
    validate_grades(judgments)
    # AP's denominator is all binary-relevant articles in the judged pool, including those missed by this variant.
    relevant_in_pool = sum(grade >= 1 for grade in judgments.values())
    if relevant_in_pool == 0:
        return 0.0
    hits = 0
    total = 0.0
    # Number ranks from 1 to 100 and count only relevant results.
    for rank, article_id in enumerate(ranked_ids[:100], 1):
        if judgments.get(article_id, 0) >= 1:
            hits += 1
            total += hits / rank  # Precision at the rank where this relevant document appeared.
    return total / relevant_in_pool


def mean_average_precision_at_100(ranks_by_query: dict[str, list[str]],
                                  judgments_by_query: dict[str, dict[str, int]]) -> float:
    """Average the AP scores of all queries."""
    if set(ranks_by_query) != set(judgments_by_query):
        raise ValueError("Rankings and judgments must cover the same queries")
    if not ranks_by_query:
        return 0.0
    # Calculate AP for each query and divide their sum by the number of queries.
    return sum(average_precision_at_100(ids, judgments_by_query[qid])
               for qid, ids in ranks_by_query.items()) / len(ranks_by_query)


def _dcg(grades: list[int]) -> float:
    """Calculate DCG for the first ten grades."""
    # Grades 0, 1, 2 gain 0, 1, 3; logarithmic discount rewards placing stronger matches near the top.
    return sum((2 ** grade - 1) / log2(rank + 1) for rank, grade in enumerate(grades[:10], 1))


def ndcg_at_10(ranked_ids: list[str], judgments: dict[str, int]) -> float:
    """Divide DCG by ideal DCG. Return 0 if the ideal DCG is 0."""
    validate_ranks(ranked_ids)
    validate_grades(judgments)
    # Sort all pooled grades from highest to lowest to get the ideal DCG.
    ideal = _dcg(sorted(judgments.values(), reverse=True))
    if ideal == 0:
        return 0.0
    return _dcg([judgments.get(article_id, 0) for article_id in ranked_ids[:10]]) / ideal
