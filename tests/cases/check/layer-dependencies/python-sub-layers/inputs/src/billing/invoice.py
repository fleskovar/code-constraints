from cdec_rules import layer

from billing.tax import TaxRule
from shared.money import Money
from shipping.parcel import Parcel


@layer("domain.billing")
class Invoice:
    """`domain.billing` has its own key. Money is in the list, TaxRule is
    inside `domain.billing`, and Parcel is neither. **One violation.**"""

    def __init__(self, total: Money, tax: TaxRule, parcel: Parcel) -> None:
        self.total: Money = total
        self.tax: TaxRule = tax
        self.parcel: Parcel = parcel
