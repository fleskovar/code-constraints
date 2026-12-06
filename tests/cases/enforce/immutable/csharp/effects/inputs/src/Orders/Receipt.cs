using System.Collections.Generic;
using CodeConstraints.Rules;

namespace Orders;

[Immutable]
public class Receipt
{
    public decimal Total;
    public List<string> Lines;

    // Constructor assignment is initialisation, not mutation.
    public Receipt(decimal total, List<string> lines)
    {
        Total = total;
        Lines = lines;
    }

    // The sanctioned "modification": a new instance over a new list. Silent.
    public Receipt WithLine(string line)
    {
        var lines = new List<string>(Lines);
        lines.Add(line);
        return new Receipt(Total, lines);
    }

    // Reads only. Silent.
    public string Formatted() { return $"{Lines.Count} line(s), {Total}"; }

    // Rebinds a field outside the constructor; the heuristic sees this too.
    public void ApplyDiscount(decimal pct)
    {
        Total = Total * (1 - pct);
    }

    // Mutates the list the field holds. Only effect inference sees it.
    public void AddLine(string line)
    {
        Lines.Add(line);
    }

    private void Reset() { Total = 0m; }

    // Mutates only through a helper; the finding is at Reset.
    public void Void() { Reset(); }
}
