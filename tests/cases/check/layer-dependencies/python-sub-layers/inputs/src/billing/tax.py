from cdec_rules import layer

from shared.money import Money
from shipping.parcel import Parcel


@layer("domain.billing.tax")
class TaxRule:
    """A sub-sub-layer with no key: the rule of `domain.billing` governs it.
    Money is permitted, Parcel is not. **One violation.**"""

    def __init__(self, rate: Money, parcel: Parcel) -> None:
        self.rate: Money = rate
        self.parcel: Parcel = parcel
