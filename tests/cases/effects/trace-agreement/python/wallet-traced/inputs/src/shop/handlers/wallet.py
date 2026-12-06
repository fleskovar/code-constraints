import asyncio

from shop.infra.db import Cache, EventBus, Pool


class InsufficientFunds(Exception):
    pass


class WalletService:
    def __init__(self, db: Pool, bus: EventBus, audit) -> None:
        self.db = db
        self.bus = bus
        self.audit = audit  # a plugin, injected at run time: its type is unknown here

    async def debit(self, wallet_id: str, amount: int) -> None:
        row = await self.db.fetchval("SELECT balance FROM wallets WHERE id = $1", wallet_id)
        balance = int(row)
        if balance < amount:
            raise InsufficientFunds(wallet_id)
        await self.db.execute("UPDATE wallets SET balance = $1 WHERE id = $2",
                              balance - amount, wallet_id)
        await self.audit.record(wallet_id, -amount)
        asyncio.create_task(self.bus.publish({"type": "WalletDebited", "id": wallet_id}))


class WalletQueries:
    def __init__(self, cache: Cache) -> None:
        self.cache = cache

    async def balance(self, wallet_id: str) -> int:
        return int(await self.cache.get_or_load(f"wallet:{wallet_id}"))
