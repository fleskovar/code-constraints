import logging

from cdec_rules import effects

from orders.bus import Bus

log = logging.getLogger(__name__)


class OrderService:
    def __init__(self, bus: Bus) -> None:
        self.bus: Bus = bus

    @effects(emits=["topic:orders.*"])
    def place(self, order_id: str) -> None:
        """Declares exactly what it does. Silent."""
        self.bus.publish("orders.placed", {"id": order_id})

    @effects(emits=["topic:orders.*"])
    def cancel(self, order_id: str) -> None:
        """Also logs, which the declaration does not list: undeclared."""
        log.warning("cancelling %s", order_id)
        self.bus.publish("orders.cancelled", {"id": order_id})

    @effects(emits=["topic:orders.*"], writes=["files"])
    def archive(self, order_id: str) -> None:
        """Declares a file write it no longer performs: stale."""
        self.bus.publish("orders.archived", {"id": order_id})
