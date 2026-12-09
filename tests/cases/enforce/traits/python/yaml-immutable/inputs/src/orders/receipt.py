class Receipt:
    def __init__(self, total: float) -> None:
        self.total = total

    def with_discount(self, pct: float) -> "Receipt":
        return Receipt(self.total * (1 - pct))

    def apply_discount(self, pct: float) -> None:
        self.total *= 1 - pct
