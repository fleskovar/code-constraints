from cdec_rules import immutable


@immutable
class Receipt:
    def __init__(self, total: float, lines: list[str]) -> None:
        # Constructor assignment is initialisation, not mutation.
        self.total: float = total
        self.lines: list[str] = lines

    def with_line(self, line: str) -> "Receipt":
        """The sanctioned 'modification': a new instance over a new list."""
        return Receipt(self.total, [*self.lines, line])

    def formatted(self) -> str:
        """Reads only."""
        return f"{len(self.lines)} line(s), {self.total:.2f}"

    def apply_discount(self, pct: float) -> None:
        """Rebinds a field outside the constructor — the heuristic sees this too."""
        self.total *= 1 - pct

    def add_line(self, line: str) -> None:
        """Mutates the list the field holds. The field is never rebound, so a
        rebinding check misses it; effect inference records M on Receipt.lines."""
        self.lines.append(line)

    def _reset(self) -> None:
        self.total = 0.0

    def void(self) -> None:
        """Mutates only through a helper. The direct site is `_reset`, which is
        where the finding goes; `void` itself is not reported twice."""
        self._reset()
