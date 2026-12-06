using System.Collections.Generic;

namespace Game;

public class Command { }

public sealed class Spawn : Command
{
    public Spawn(int what) { What = what; }
    public int What;
}

public interface ISystem
{
    void Collect(Planner planner, int frame);
}

public sealed class Planner
{
    private readonly List<ISystem> _systems;
    public List<Command> Commands = new List<Command>();
    public int Count;

    public Planner(List<ISystem> systems) { _systems = systems; }

    public List<Command> Plan(int frame)
    {
        Commands.Clear();
        foreach (var s in _systems)
            s.Collect(this, frame);
        Count = Commands.Count;
        return Commands;
    }
}

public sealed class SpawnSystem : ISystem
{
    private List<int> Due(int frame) { return new List<int> { frame }; }

    public void Collect(Planner planner, int frame)
    {
        foreach (var spawn in Due(frame))
            planner.Commands.Add(new Spawn(spawn));
    }
}

public sealed class AuditSystem : ISystem
{
    private Planner _lastPlanner;

    public void Collect(Planner planner, int frame)
    {
        _lastPlanner = planner;    // retains the handle
        planner.Count += 1;        // writes a field the owner overwrites later
    }
}
