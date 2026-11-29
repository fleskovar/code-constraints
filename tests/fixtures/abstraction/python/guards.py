"""Guard clauses. Expected: each pair is a guard-extension with a score of 1.0. The
second function of each pair is the first one plus a guard: an early `return` of a
constant, or a `raise`. The token score of each pair is lower, because the guard adds
tokens that the first function does not have."""


def total_price(items: list[dict[str, float]]) -> float:
    total = 0.0
    for item in items:
        if item["quantity"] > 0:
            total += item["price"] * item["quantity"]
    return round(total, 2)


def checked_total_price(items: list[dict[str, float]]) -> float:
    if not items:
        return 0.0
    total = 0.0
    for item in items:
        if item["quantity"] > 0:
            total += item["price"] * item["quantity"]
    return round(total, 2)


def average_rating(reviews: list[dict[str, int]]) -> float:
    scores = [review["stars"] for review in reviews if review.get("verified")]
    total = sum(scores)
    count = len(scores)
    return round(total / max(count, 1), 1)


def strict_average_rating(reviews: list[dict[str, int]]) -> float:
    if reviews is None:
        raise ValueError("reviews must be a list")
    scores = [review["stars"] for review in reviews if review.get("verified")]
    total = sum(scores)
    count = len(scores)
    return round(total / max(count, 1), 1)
