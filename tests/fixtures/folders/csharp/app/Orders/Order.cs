using CodeConstraints.Rules;

namespace Orders;

[Immutable]
public class Order
{
    public int Total;

    public void Change(int total) { this.Total = total; }

    [Locked]
    public string Label() => "Order";
}
