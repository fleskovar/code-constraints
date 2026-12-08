from functools import cached_property

from cdec_rules import stateless


@stateless(mode="init")
class Pricer:
    def __init__(self, rate: float) -> None:
        # Construction: these writes set the starting values.
        self.rate = rate
        self.history: list[float] = []

    def quote(self, amount: float) -> float:
        """Reads only."""
        return amount * self.rate

    def with_rate(self, rate: float) -> "Pricer":
        """The sanctioned 'change': a new object."""
        return Pricer(rate)

    def retune(self, rate: float) -> None:
        """Reassigns a field after construction."""
        self.rate = rate

    def remember(self, amount: float) -> None:
        """Changes a field in place."""
        self.history.append(amount)

    @cached_property
    def label(self) -> str:
        """A cache: filled on the first call, kept after."""
        return f"x{self.rate}"
