// Guards, side effects and constants, the C# twin of guards.py and effects.py.
// Expected:
// - TotalPrice and CheckedTotalPrice are a guard-extension: the second one only adds a
//   guard clause.
// - OrderTotal and AuditedOrderTotal are an effect-mismatch: the second one also writes
//   into the order that the caller gave.
// - OrderTotal and MemberOrderTotal are parameterizable: only the discount threshold
//   is different.
// - BuildReport writes only into a list that it creates itself, so its writes are not
//   side effects.

using System.Collections.Generic;
using System.Linq;

namespace Examples.Pricing;

public class Line
{
    public decimal Price { get; set; }
    public int Quantity { get; set; }
}

public class PurchaseOrder
{
    public int Id { get; set; }
    public List<Line> Lines { get; } = new();
    public bool Audited { get; set; }
}

public static class Pricing
{
    public static decimal TotalPrice(List<Line> lines, decimal taxRate)
    {
        decimal total = 0m;
        foreach (var line in lines)
        {
            total += line.Price * line.Quantity;
        }
        return total * (1 + taxRate);
    }

    public static decimal CheckedTotalPrice(List<Line> items, decimal rate)
    {
        if (items.Count == 0)
        {
            return 0m;
        }
        decimal sum = 0m;
        foreach (var item in items)
        {
            sum += item.Price * item.Quantity;
        }
        return sum * (1 + rate);
    }

    public static decimal OrderTotal(PurchaseOrder order, decimal rate)
    {
        var subtotal = order.Lines.Sum(line => line.Price * line.Quantity);
        if (subtotal > 100m)
        {
            subtotal -= subtotal * rate;
        }
        var shipping = subtotal > 50m ? 0m : 4.99m;
        return decimal.Round(subtotal + shipping, 2);
    }

    public static decimal AuditedOrderTotal(PurchaseOrder order, decimal rate)
    {
        var subtotal = order.Lines.Sum(line => line.Price * line.Quantity);
        if (subtotal > 100m)
        {
            subtotal -= subtotal * rate;
        }
        var shipping = subtotal > 50m ? 0m : 4.99m;
        order.Audited = true;
        return decimal.Round(subtotal + shipping, 2);
    }

    public static decimal MemberOrderTotal(PurchaseOrder order, decimal rate)
    {
        var subtotal = order.Lines.Sum(line => line.Price * line.Quantity);
        if (subtotal > 25m)
        {
            subtotal -= subtotal * rate;
        }
        var shipping = subtotal > 50m ? 0m : 4.99m;
        return decimal.Round(subtotal + shipping, 2);
    }

    public static string BuildReport(List<PurchaseOrder> orders)
    {
        var lines = new List<string>();
        foreach (var order in orders)
        {
            lines.Add($"{order.Id}: {order.Lines.Count}");
        }
        lines.Sort();
        return string.Join("\n", lines);
    }
}
