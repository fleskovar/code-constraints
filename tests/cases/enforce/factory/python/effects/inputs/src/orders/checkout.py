from orders import receipt
from orders.factory import ReceiptFactory
from orders.receipt import Receipt
from orders.receipt import Receipt as Slip


class CheckoutService:
    def __init__(self, receipts: ReceiptFactory) -> None:
        self.receipts: ReceiptFactory = receipts

    def checkout(self, total: float) -> Receipt:
        """Delegates construction. Silent."""
        return self.receipts.for_total(total)

    def quick_receipt(self, total: float) -> Receipt:
        """A shortcut around the designated factory. Both analyses see it."""
        return Receipt(total)

    def aliased(self, total: float) -> Receipt:
        """The same shortcut under an import alias. Only resolution sees it."""
        return Slip(total)

    def qualified(self, total: float) -> Receipt:
        """The same shortcut through the module. The heuristic matches the
        attribute name, so both analyses see it."""
        return receipt.Receipt(total)
