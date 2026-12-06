from orders.receipt import Receipt


class Till:
    """Not tagged — but it writes the fields of a tagged class."""

    def __init__(self) -> None:
        self.last: Receipt | None = None

    def close(self, receipt: Receipt) -> None:
        """A write from another class: Receipt's methods are clean, yet the
        value changes under its holders' feet."""
        receipt.total = 0.0
        receipt.lines.clear()
        self.last = receipt

    def open(self) -> Receipt:
        """Builds a receipt and fills it in before anyone else can see it.
        Writes to a fresh object are construction, not mutation: silent."""
        r = Receipt(0.0, [])
        r.lines.append("opened")
        return r
