from cdec_rules import layer

from billing.invoice import Invoice


@layer("infrastructure.db")
class InvoiceTable:
    """`infrastructure: [domain]` governs it. A listed layer permits its
    sub-layers, so `domain.billing` is permitted."""

    def save(self, invoice: Invoice) -> None:
        pass
