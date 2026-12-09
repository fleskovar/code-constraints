class AuditEntry:
    pass


class Receipt:
    pass


class OrderService:
    def checkout(self) -> Receipt:
        AuditEntry()
        return Receipt()


def build_receipt() -> Receipt:
    return Receipt()
