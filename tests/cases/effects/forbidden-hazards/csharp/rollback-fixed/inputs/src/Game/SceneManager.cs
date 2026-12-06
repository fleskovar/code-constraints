using System.Collections.Concurrent;

namespace Game;

public struct Packet { public int Frame; public Input Input; }

public struct EntityId { public int Index; public int Generation; }

public struct EntitySlot
{
    public bool Invulnerable;
    public float Position;
    public EntitySlot Moved(Input input) { return this; }
}

public struct Input { public float Move; }

public sealed class Snapshot
{
    public Snapshot(int frame) { Frame = frame; }
    public int Frame;
}

public sealed class InputBuffer
{
    public int LatestConfirmed() { return 0; }
    public Input Remote(int frame) { return default; }
    public Input Predicted(int frame) { return default; }
    public Input For(int frame) { return default; }
    public void MarkConfirmed(int frame, Input input) { }
    public void Write(int frame, Input input) { }
}

public sealed class SceneManager
{
    public static SceneManager Instance;
    private readonly EntitySlot[] _entities = new EntitySlot[64];
    private readonly Snapshot[] _ring = new Snapshot[600];
    private readonly InputBuffer _inputs;      // written by the simulation only
    private readonly ConcurrentQueue<Packet> _incoming;   // the network thread enqueues here
    private readonly Game.View.ViewerRegistry _viewers;
    private int _frame;

    public SceneManager(InputBuffer inputs, ConcurrentQueue<Packet> incoming,
                        Game.View.ViewerRegistry viewers)
    {
        _inputs = inputs;
        _incoming = incoming;
        _viewers = viewers;
    }

    public bool TryGetEntity(EntityId id, out EntitySlot e) { e = default; return true; }

    public void AdvanceFrame()
    {
        while (_incoming.TryDequeue(out Packet packet))
            _inputs.Write(packet.Frame, packet.Input);
        int confirmed = _inputs.LatestConfirmed();
        Input remote = _inputs.Remote(confirmed);
        if (!remote.Equals(_inputs.Predicted(confirmed)))
        {
            _inputs.MarkConfirmed(confirmed, remote);
            Restore(_ring[confirmed % _ring.Length]);
            for (int f = confirmed; f < _frame; f++)
                Tick(f, _inputs.For(f));
        }
        Tick(_frame, _inputs.For(_frame));
        _frame++;
        _viewers.Reconcile(_entities);
    }

    private void Restore(Snapshot snapshot)
    {
        _frame = snapshot.Frame;
        for (int i = 0; i < _entities.Length; i++)
            _entities[i] = default;
    }

    private void Tick(int frame, Input input)
    {
        for (int i = 0; i < _entities.Length; i++)
            _entities[i] = _entities[i].Moved(input);
        _ring[frame % _ring.Length] = new Snapshot(frame);
    }
}
