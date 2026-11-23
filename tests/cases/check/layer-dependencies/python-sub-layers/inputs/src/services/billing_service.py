from cdec_rules import layer

from billing.invoice import Invoice
from db.tables import InvoiceTable


@layer("application")
class BillingService:
    """`application: [domain]`. Invoice is permitted. InvoiceTable is in
    `infrastructure.db`, which is not. **One violation.**"""

    def __init__(self, invoice: Invoice, table: InvoiceTable) -> None:
        self.invoice: Invoice = invoice
        self.table: InvoiceTable = table
