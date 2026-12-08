from cdec_rules import stateless


@stateless(mode="init")
class Pricer:
    def __init__(self, rate: float) -> None:
        self.rate = rate
        self.history: list[float] = []

    def price(self, x: float) -> float:
        return x * self.rate

    def remember(self, x: float) -> None:
        self.history.append(x)
