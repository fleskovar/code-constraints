namespace Net;

using System.Collections.Concurrent;
using Game;

public sealed class Receiver
{
    private readonly ConcurrentQueue<Packet> _incoming;

    public Receiver(ConcurrentQueue<Packet> incoming) { _incoming = incoming; }

    public void OnPacket(Packet packet)
    {
        _incoming.Enqueue(packet);
    }
}
