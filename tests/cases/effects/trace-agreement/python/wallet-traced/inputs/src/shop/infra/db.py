class Pool:
    """A connection pool. Its effects come from `.cdec/effects.yaml`."""

    async def fetchval(self, sql: str, *args: object) -> object: ...

    async def execute(self, sql: str, *args: object) -> str: ...

    def transaction(self) -> "Transaction": ...


class Transaction:
    async def __aenter__(self) -> "Transaction": ...

    async def __aexit__(self, *exc: object) -> None: ...


class EventBus:
    async def publish(self, event: dict) -> None: ...


class Cache:
    """A Redis-backed cache. `.cdec/effects.yaml` says `get_or_load` only reads."""

    async def get_or_load(self, key: str) -> object: ...
