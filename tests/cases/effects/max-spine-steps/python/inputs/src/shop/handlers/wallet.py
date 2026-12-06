import asyncio

from shop.infra.db import EventBus, Pool


class InsufficientFunds(Exception):
    pass


class WalletService:
    def __init__(self, db: Pool, bus: EventBus) -> None:
        self.db = db
        self.bus = bus

    async def debit(self, wallet_id: str, amount: int) -> None:
        row = await self.db.fetchval("SELECT balance FROM wallets WHERE id = $1", wallet_id)
        balance = int(row)
        if balance < amount:
            raise InsufficientFunds(wallet_id)
        await self.db.execute("UPDATE wallets SET balance = $1 WHERE id = $2",
                              balance - amount, wallet_id)
        asyncio.create_task(self.bus.publish({"type": "WalletDebited", "id": wallet_id}))


class WalletServiceFixed:
    """The same debit, fixed: one atomic UPDATE, and the event written to an
    outbox table in the same transaction (a relay publishes it)."""

    def __init__(self, db: Pool) -> None:
        self.db = db

    async def debit(self, wallet_id: str, amount: int) -> None:
        async with self.db.transaction():
            status = await self.db.execute(
                "UPDATE wallets SET balance = balance - $1 WHERE id = $2 AND balance >= $1",
                amount, wallet_id)
            if status == "UPDATE 0":
                raise InsufficientFunds(wallet_id)
            await self.db.execute("INSERT INTO outbox (type, wallet_id) VALUES ($1, $2)",
                                  "WalletDebited", wallet_id)
