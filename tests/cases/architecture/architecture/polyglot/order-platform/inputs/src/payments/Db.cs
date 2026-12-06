namespace Payments;

public class Db
{
    public Task<int> ExecuteAsync(string sql, params object[] args) => Task.FromResult(0);
}
