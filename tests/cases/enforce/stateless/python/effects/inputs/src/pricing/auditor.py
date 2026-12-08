from pricing.pricer import Pricer


class Auditor:
    def reset(self, p: Pricer) -> None:
        p.rate = 1.0
