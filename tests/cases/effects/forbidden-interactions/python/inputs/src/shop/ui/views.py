from shop.domain.cart import Cart


class CartView:
    """Reads the cart: allowed."""

    def __init__(self, cart: Cart) -> None:
        self.cart = cart

    def render(self) -> str:
        return f"{self.cart.count()} items, {self.cart.total}"


class AddButton:
    """Writes the cart through a domain method: forbidden."""

    def __init__(self, cart: Cart) -> None:
        self.cart = cart

    def on_click(self, item: str) -> None:
        self.cart.add(item, 10)


class ResetLink:
    """Writes a domain field directly: forbidden."""

    def __init__(self, cart: Cart) -> None:
        self.cart = cart

    def on_click(self) -> None:
        self.cart.total = 0
