"""Two classes with the same shape. Expected: the classes match (shared method names),
and their `get`/`add` methods match pair by pair. A generic `Repository[T]` is the
abstraction to extract."""

from dataclasses import dataclass


@dataclass
class User:
    id: int
    name: str


@dataclass
class Order:
    id: int
    total: float


class UserRepository:
    def __init__(self) -> None:
        self._items: dict[int, User] = {}

    def get(self, item_id: int) -> User:
        if item_id not in self._items:
            raise KeyError(f"no user with id {item_id}")
        item = self._items[item_id]
        print(f"loaded user {item_id}")
        return item

    def add(self, item: User) -> None:
        if item.id in self._items:
            raise ValueError(f"user {item.id} exists")
        self._items[item.id] = item
        print(f"stored user {item.id}")

    def delete(self, item_id: int) -> None:
        self._items.pop(item_id, None)


class OrderRepository:
    def __init__(self) -> None:
        self._orders: dict[int, Order] = {}

    def get(self, order_id: int) -> Order:
        if order_id not in self._orders:
            raise KeyError(f"no order with id {order_id}")
        order = self._orders[order_id]
        print(f"loaded order {order_id}")
        return order

    def add(self, order: Order) -> None:
        if order.id in self._orders:
            raise ValueError(f"order {order.id} exists")
        self._orders[order.id] = order
        print(f"stored order {order.id}")

    def delete(self, order_id: int) -> None:
        self._orders.pop(order_id, None)
