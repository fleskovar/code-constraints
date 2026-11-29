"""Side effects. Expected: `order_total` and `audited_order_total` are an
effect-mismatch. They compute the same total, but the second one also writes into the
order that the caller gave. The token score is higher than the verdict score, because
the token score does not see that one line is a side effect.

`build_report` writes only into lists that it creates itself (`lines`), so these writes
are not side effects."""


def order_total(order: dict, rate: float) -> float:
    subtotal = sum(line["price"] * line["qty"] for line in order["lines"])
    if subtotal > 100:
        subtotal -= subtotal * rate
    shipping = 0.0 if subtotal > 50 else 4.99
    return round(subtotal + shipping, 2)


def audited_order_total(order: dict, rate: float) -> float:
    subtotal = sum(line["price"] * line["qty"] for line in order["lines"])
    if subtotal > 100:
        subtotal -= subtotal * rate
    shipping = 0.0 if subtotal > 50 else 4.99
    order["audited"] = True
    return round(subtotal + shipping, 2)


def build_report(orders: list[dict]) -> str:
    lines = []
    for order in orders:
        lines.append(f"{order['id']}: {order['total']:.2f}")
    lines.sort()
    return "\n".join(lines)
