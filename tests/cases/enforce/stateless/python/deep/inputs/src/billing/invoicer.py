from decimal import Decimal
from enum import Enum

from cdec_rules import stateless
from billing.clock import Clock
from billing.repo import Repo
from vendor.metrics import Metrics


class Currency(Enum):
    EUR = "EUR"


@stateless(mode="init", deep=True, allow=["Metrics"])
class Invoicer:
    def __init__(self, rate: Decimal, currency: Currency, clock: Clock,
                 codes: frozenset[str], metrics: Metrics, repo: Repo,
                 lines: list[str], hook) -> None:
        self.rate = rate
        self.currency = currency
        self.clock = clock
        self.codes = codes
        self.metrics = metrics
        self.repo = repo
        self.lines = lines
        self.hook = hook
