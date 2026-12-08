from cdec_rules import stateless


@stateless
class Clock:
    def now(self) -> int:
        return 0
