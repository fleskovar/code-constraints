import requests


class PriceFeed:
    """Infrastructure. Its effects are allowed here, and only here."""

    def latest(self, sku: str) -> float:
        return float(requests.get(f"https://prices/{sku}").text)

    def publish(self, sku: str, price: float) -> None:
        requests.post(f"https://prices/{sku}", json={"price": price})
