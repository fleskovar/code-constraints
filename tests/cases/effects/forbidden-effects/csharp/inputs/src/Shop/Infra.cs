using System.IO;

namespace Shop.Infra;

// Infrastructure: its effects are allowed here.
public class PriceArchive
{
    public string Load(string sku) { return File.ReadAllText($"prices/{sku}.txt"); }

    public void Store(string sku, decimal price) { File.WriteAllText($"prices/{sku}.txt", price.ToString()); }
}
