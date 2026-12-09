namespace Orders
{
    public class Receipt { }

    public class ReceiptFactory
    {
        public Receipt Create() { return new Receipt(); }
    }

    public class CheckoutService
    {
        public Receipt QuickReceipt() { return new Receipt(); }
    }
}
