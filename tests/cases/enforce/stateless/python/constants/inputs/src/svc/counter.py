from typing import Final

from cdec_rules import stateless


@stateless(mode="constants")
class Counter:
    LIMIT = 10
    TIMEOUT: Final = 5

    def __init__(self) -> None:
        self.count = 0

    def peek(self) -> int:
        return self.count + self.LIMIT
