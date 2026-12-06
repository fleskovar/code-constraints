using System.Collections.Generic;

namespace Orders;

// Not tagged, but it writes the fields of a tagged class.
public class Till
{
    private Receipt? _last;

    public void Close(Receipt receipt)
    {
        receipt.Total = 0m;
        receipt.Lines.Clear();
        _last = receipt;
    }

    // Writes to a receipt it has just built: construction, silent.
    public Receipt Open()
    {
        var r = new Receipt(0m, new List<string>());
        r.Lines.Add("opened");
        return r;
    }
}
