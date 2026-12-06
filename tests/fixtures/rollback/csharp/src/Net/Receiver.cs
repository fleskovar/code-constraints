namespace Net;

using Game;

public struct Packet { public int Frame; public Input Input; }

public sealed class Receiver
{
    private readonly InputBuffer _inputs;

    public Receiver(InputBuffer inputs) { _inputs = inputs; }

    public void OnPacket(Packet packet)
    {
        _inputs.Write(packet.Frame, packet.Input);
    }
}
