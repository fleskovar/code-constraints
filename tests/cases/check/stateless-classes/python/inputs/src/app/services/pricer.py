class Pricer:
    def __init__(self, rate: float) -> None:
        self.rate = rate

    def price(self, x: float) -> float:
        return x * self.rate


class Throttle:
    def __init__(self) -> None:
        self.calls = 0

    def hit(self) -> None:
        self.calls += 1
