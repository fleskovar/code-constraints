from cdec_rules import stateless


@stateless
class Counter:
    """Holds a limit and a count: both are attributes, so both are state."""

    LIMIT = 10

    def __init__(self) -> None:
        self.count = 0

    def peek(self) -> int:
        return self.count + 1


@stateless
class Formatter:
    """Methods only. `__slots__ = ()` is housekeeping, not state."""

    __slots__ = ()

    def render(self, n: int) -> str:
        return f"#{n}"
