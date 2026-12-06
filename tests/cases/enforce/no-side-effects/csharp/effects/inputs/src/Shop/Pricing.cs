using System;
using System.Collections.Generic;
using System.Linq;
using CodeConstraints.Rules;

namespace Shop;

public class Pricing
{
    private readonly IQuoteStore _store;

    public Pricing(IQuoteStore store) { _store = store; }

    // Builds and fills a local list. Silent.
    [NoSideEffects]
    public decimal Quote(List<decimal> prices)
    {
        var taxed = new List<decimal>();
        foreach (var p in prices) taxed.Add(p * 1.2m);
        return taxed.Sum();
    }

    // The only implementation of the port writes the database.
    [NoSideEffects]
    public decimal QuoteAndKeep(List<decimal> prices)
    {
        var total = Quote(prices);
        _store.Save(total);
        return total;
    }

    // Reads the clock.
    [NoSideEffects]
    public (decimal, DateTime) Stamped(List<decimal> prices)
    {
        return (Quote(prices), DateTime.UtcNow);
    }

    // Sorts the caller's list in place.
    [NoSideEffects]
    public List<decimal> Normalise(List<decimal> prices)
    {
        prices.Sort();
        return prices;
    }
}
