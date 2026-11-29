"""Typed functions. Expected: the two CSV loaders are parameterizable (same signature):
only their string constants differ. The two averages are paired (one signature is a
subset of the other), but `mean_weight` adds a filter, so they score 0.65 and show
only with --threshold 0.6. `count_rows` is never compared with the loaders (different
return type), although its body is close."""

import csv


def load_users(path: str) -> list[dict[str, str]]:
    """Load the active users from a CSV file."""
    rows = []
    with open(path, newline="", encoding="utf-8") as handle:
        for record in csv.DictReader(handle):
            if record["status"] == "active":
                rows.append({key.strip(): value.strip() for key, value in record.items()})
    return rows


def load_orders(filename: str) -> list[dict[str, str]]:
    result = []
    with open(filename, newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            if row["state"] == "paid":
                result.append({k.strip(): v.strip() for k, v in row.items()})
    return result


def count_rows(path: str) -> int:
    total = 0
    with open(path, newline="", encoding="utf-8") as handle:
        for record in csv.DictReader(handle):
            if record["status"] == "active":
                total += len({key.strip(): value.strip() for key, value in record.items()})
    return total


def mean_price(prices: list[float]) -> float:
    valid = [p for p in prices if p is not None]
    if not valid:
        return 0.0
    total = sum(valid)
    return round(total / len(valid), 2)


def mean_weight(weights: list[float], skip_zero: bool) -> float:
    valid = [w for w in weights if w is not None and not (skip_zero and w == 0)]
    if not valid:
        return 0.0
    total = sum(valid)
    return round(total / len(valid), 3)
