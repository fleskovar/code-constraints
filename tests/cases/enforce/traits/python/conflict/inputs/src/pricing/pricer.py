from cdec_rules import stateless


@stateless(mode="init")
class Pricer:
    def __init__(self, rate: float) -> None:
        self.rate = rate

    def retune(self, rate: float) -> None:
        self.rate = rate
