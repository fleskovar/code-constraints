class LegacyCache:
    def __init__(self) -> None:
        self.items: dict[str, int] = {}

    def put(self, k: str) -> None:
        self.items[k] = 1
