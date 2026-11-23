from cdec_rules import layer


@layer("domain.shared")
class Money:
    """The leaf of the domain. `domain.shared: []`."""

    def __init__(self, cents: int) -> None:
        self.cents: int = cents
