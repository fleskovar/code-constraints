from money.cash import Cash
from orders.model import Order


class Panel(Order):
    cash: Cash

    def total_of(self, rows):
        out = 0
        for row in rows:
            out += row.total
        return out
