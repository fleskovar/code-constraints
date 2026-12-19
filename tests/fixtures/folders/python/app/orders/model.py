from cdec_rules import immutable, locked


@immutable
class Order:
    total: int = 0

    def change(self, total):
        self.total = total

    @locked
    def label(self):
        return f"Order {self.total}"


def compute(rows):
    out = 0
    for row in rows:
        out += row.total
    return out
