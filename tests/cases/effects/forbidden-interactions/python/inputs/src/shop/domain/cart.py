class Cart:
    def __init__(self) -> None:
        self.items: list[str] = []
        self.total = 0

    def add(self, item: str, price: int) -> None:
        self.items.append(item)
        self.total += price

    def count(self) -> int:
        return len(self.items)
