using Microsoft.EntityFrameworkCore;

namespace Shop;

// The port the domain sees. It names no database.
public interface IQuoteStore
{
    void Save(decimal total);
}

// The adapter. Its write reaches the domain through dispatch.
public class SqlQuoteStore : IQuoteStore
{
    private readonly DbContext _db;

    public SqlQuoteStore(DbContext db) { _db = db; }

    public void Save(decimal total)
    {
        _db.SaveChanges();
    }
}
