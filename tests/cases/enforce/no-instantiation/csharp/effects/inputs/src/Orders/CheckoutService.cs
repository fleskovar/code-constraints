using CodeConstraints.Rules;

namespace Orders;

// An orchestrator: it wires collaborators together, it does not build them.
// `AuditEntry` is the one exception, declared in `Allow`.
[NoInstantiation(Allow = new[] { "AuditEntry" })]
public class CheckoutService
{
    public void Checkout(decimal total)
    {
        AuditEntry entry = new("checkout");  // target-typed, and allowed
    }

    // `Receipt` is not in `Allow`. Both analyses see it.
    public Receipt QuickReceipt(decimal total) { return new Receipt(total); }

    // Target-typed through the return type. Only effects analysis sees it.
    public Receipt Implicit(decimal total) => new(total);
}
