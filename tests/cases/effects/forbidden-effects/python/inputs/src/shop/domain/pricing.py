import logging

from shop.infra.repo import PriceFeed

log = logging.getLogger(__name__)


class Pricing:
    def __init__(self, feed: PriceFeed) -> None:
        self.feed: PriceFeed = feed

    def discount(self, price: float, pct: float) -> float:
        """Arithmetic, plus a log line that `allow` permits. Silent."""
        log.debug("discounting %s", price)
        return price * (1 - pct)

    def current(self, sku: str) -> float:
        """Reads the network through a collaborator: R on http."""
        return self.feed.latest(sku)

    def reprice(self, sku: str, pct: float) -> None:
        """Reads and writes the network, both through the collaborator."""
        price = self.discount(self.feed.latest(sku), pct)
        self.feed.publish(sku, price)
