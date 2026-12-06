namespace Orders;

public class CheckoutService
{
    private readonly ReceiptFactory _receipts;

    public CheckoutService(ReceiptFactory receipts) { _receipts = receipts; }

    // Delegates construction. Silent.
    public Receipt Checkout(decimal total) { return _receipts.ForTotal(total); }

    // A shortcut around the designated factory. Both analyses see it.
    public Receipt QuickReceipt(decimal total) { return new Receipt(total); }

    // Target-typed `new(...)`: the type comes from the declaration.
    public Receipt TargetTyped(decimal total)
    {
        Receipt r = new(total);
        return r;
    }

    // Fully qualified type name.
    public Receipt Qualified(decimal total) { return new Orders.Receipt(total); }
}
