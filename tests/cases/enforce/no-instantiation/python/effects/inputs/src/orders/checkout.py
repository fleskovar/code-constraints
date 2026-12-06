from cdec_rules import no_instantiation

from orders.models import AuditEntry, Receipt
from orders.models import Receipt as Slip


def make_label(text: str) -> str:
    """A function, not a class: calling it is not an instantiation."""
    return text.upper()


@no_instantiation(allow=["AuditEntry"])
class CheckoutService:
    """An orchestrator: it wires collaborators together, it does not build
    them. `AuditEntry` is the one exception, declared in `allow`."""

    def checkout(self, total: float) -> None:
        entry = AuditEntry("checkout")  # allowed by name
        label = make_label(entry.action)  # a function call: silent
        print(label)

    def quick_receipt(self, total: float) -> Receipt:
        """`Receipt` is not in `allow`. Both analyses see it."""
        return Receipt(total)

    def aliased(self, total: float) -> Receipt:
        """The same construction under an import alias. The heuristic reports it
        under the alias (`aliased->Slip`); resolution names the real type."""
        return Slip(total)
