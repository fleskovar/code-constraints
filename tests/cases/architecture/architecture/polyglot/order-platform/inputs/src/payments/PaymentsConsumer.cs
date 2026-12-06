using Confluent.Kafka;
using Stripe;

namespace Payments;

public class PaymentsConsumer
{
    private readonly IConsumer<string, string> _consumer;
    private readonly Db _db;

    public PaymentsConsumer(IConsumer<string, string> consumer, Db db)
    {
        _consumer = consumer;
        _db = db;
    }

    public void Start()
    {
        _consumer.Subscribe("orders");
    }

    // OrderPlaced -> a pending payment.
    public async Task HandleAsync(string orderId, long amount)
    {
        await _db.ExecuteAsync("INSERT INTO payments (order_id, amount) VALUES (@id, @amount)", orderId, amount);
        // The change under review: Payments now writes the orders table itself.
        await _db.ExecuteAsync("UPDATE orders SET status = 'paid' WHERE id = @id", orderId);
    }

    // Charging the card is its own step, retried by the job runner.
    public async Task CaptureAsync(long amount)
    {
        var intents = new PaymentIntentService();
        await intents.CreateAsync(new PaymentIntentCreateOptions { Amount = amount, Currency = "eur" });
    }
}
