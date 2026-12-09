namespace Orders
{
    public class Receipt
    {
        private decimal _total;

        public Receipt(decimal total) { _total = total; }

        public Receipt WithDiscount(decimal pct) { return new Receipt(_total * (1 - pct)); }

        public void ApplyDiscount(decimal pct) { _total = _total * (1 - pct); }
    }
}
