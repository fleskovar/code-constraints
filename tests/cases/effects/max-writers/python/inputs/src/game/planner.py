class Command: ...


class Spawn(Command):
    def __init__(self, what: int) -> None:
        self.what = what


class System:
    def collect(self, planner: "Planner", frame: int) -> None: ...


class Planner:
    def __init__(self, systems: list[System]):
        self.systems = systems
        self.commands: list[Command] = []
        self.count = 0

    def plan(self, frame: int) -> list[Command]:
        self.commands.clear()
        for s in self.systems:
            s.collect(self, frame)
        self.count = len(self.commands)
        return self.commands


class SpawnSystem(System):
    def due(self, frame: int) -> list[int]:
        return [frame]

    def collect(self, planner: Planner, frame: int) -> None:
        for spawn in self.due(frame):
            planner.commands.append(Spawn(spawn))


class AuditSystem(System):
    def __init__(self) -> None:
        self.last_planner: Planner | None = None

    def collect(self, planner: Planner, frame: int) -> None:
        self.last_planner = planner        # retains the handle
        planner.count += 1                 # writes a field the owner overwrites later
