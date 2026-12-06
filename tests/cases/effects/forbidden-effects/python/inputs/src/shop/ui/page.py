from shop.domain.pricing import Pricing


class PricePage:
    def __init__(self, pricing: Pricing) -> None:
        self.pricing: Pricing = pricing

    def show(self, sku: str) -> str:
        """Reads only. The ui rule forbids W, not R: silent."""
        return f"{self.pricing.current(sku):.2f}"

    def on_click(self, sku: str) -> None:
        """A button handler that writes, two calls deep."""
        self.pricing.reprice(sku, 0.1)

    def on_hook(self, callback) -> None:
        """Calls what it was handed. `unknown: true` turns this into a finding."""
        callback()
