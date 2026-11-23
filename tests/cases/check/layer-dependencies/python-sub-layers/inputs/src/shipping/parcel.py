from cdec_rules import layer

from billing.invoice import Invoice


@layer("domain.shipping")
class Parcel:
    """No key for `domain.shipping`: the rule of `domain` governs it, and
    `domain.billing` is inside `domain`. The reference is free."""

    def __init__(self, invoice: Invoice) -> None:
        self.invoice: Invoice = invoice
