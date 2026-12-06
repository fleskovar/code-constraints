import logging
import time

from cdec_rules import no_side_effects

from shop.store import QuoteStore

log = logging.getLogger(__name__)


class Pricing:
    def __init__(self, store: QuoteStore) -> None:
        self.store: QuoteStore = store

    @no_side_effects
    def quote(self, prices: list[float]) -> float:
        """Builds and fills a local list: changing what you just made is not a
        side effect. Silent."""
        taxed = []
        for p in prices:
            taxed.append(p * 1.2)
        return sum(taxed)

    @no_side_effects
    def quote_and_keep(self, prices: list[float]) -> float:
        """Calls the port, and the only implementation writes the database."""
        total = self.quote(prices)
        self.store.save(total)
        return total

    @no_side_effects
    def stamped(self, prices: list[float]) -> tuple[float, float]:
        """Reads the clock: the same input gives a different output."""
        return self.quote(prices), time.time()

    @no_side_effects
    def normalise(self, prices: list[float]) -> list[float]:
        """Sorts the caller's list in place."""
        prices.sort()
        return prices

    @no_side_effects(allow=["log"])
    def explained(self, prices: list[float]) -> float:
        """Logs, which `allow` permits."""
        total = self.quote(prices)
        log.info("quoted %s", total)
        return total
