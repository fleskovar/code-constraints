// Two classes with the same shape, the C# twin of repositories.py. Expected: the
// classes match (shared method names), and their Get/Add methods match pair by pair.
// A generic Repository<T> is the abstraction to extract.

using System;
using System.Collections.Generic;

namespace Examples.Repositories;

public record User(int Id, string Name);

public record Order(int Id, decimal Total);

public class UserRepository
{
    private readonly Dictionary<int, User> items = new();

    public User Get(int itemId)
    {
        if (!items.ContainsKey(itemId))
        {
            throw new KeyNotFoundException($"no user with id {itemId}");
        }
        var item = items[itemId];
        Console.WriteLine($"loaded user {itemId}");
        return item;
    }

    public void Add(User item)
    {
        if (items.ContainsKey(item.Id))
        {
            throw new ArgumentException($"user {item.Id} exists");
        }
        items[item.Id] = item;
        Console.WriteLine($"stored user {item.Id}");
    }

    public void Delete(int itemId)
    {
        items.Remove(itemId);
    }
}

public class OrderRepository
{
    private readonly Dictionary<int, Order> orders = new();

    public Order Get(int orderId)
    {
        if (!orders.ContainsKey(orderId))
        {
            throw new KeyNotFoundException($"no order with id {orderId}");
        }
        var order = orders[orderId];
        Console.WriteLine($"loaded order {orderId}");
        return order;
    }

    public void Add(Order order)
    {
        if (orders.ContainsKey(order.Id))
        {
            throw new ArgumentException($"order {order.Id} exists");
        }
        orders[order.Id] = order;
        Console.WriteLine($"stored order {order.Id}");
    }

    public void Delete(int orderId)
    {
        orders.Remove(orderId);
    }
}
