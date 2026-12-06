using System;
using Shop.Infra;

namespace Shop.Domain;

public class Pricing
{
    private readonly PriceArchive _archive;

    public Pricing(PriceArchive archive) { _archive = archive; }

    // Arithmetic only. Silent.
    public decimal Discount(decimal price, decimal pct) { return price * (1 - pct); }

    // Reads a file through the collaborator: R on files.
    public decimal Current(string sku) { return decimal.Parse(_archive.Load(sku)); }

    // Reads the clock: N.
    public bool IsSale() { return DateTime.UtcNow.DayOfWeek == DayOfWeek.Friday; }

    // Writes through the collaborator, after a discount: W on files.
    public void Reprice(string sku, decimal price, decimal pct)
    {
        _archive.Store(sku, Discount(price, pct));
    }
}
