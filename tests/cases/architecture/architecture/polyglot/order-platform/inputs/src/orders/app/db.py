class Database:
    """A connection pool. Its effects come from `effects.yaml` (`sql: true`)."""

    async def execute(self, sql: str, *args: object) -> str: ...
