from aiokafka import AIOKafkaProducer

from app.db import Database


class OrderService:
    def __init__(self, db: Database, producer: AIOKafkaProducer) -> None:
        self.db = db
        self.producer = producer

    async def place(self, order_id: str, amount: int) -> None:
        await self.db.execute(
            "INSERT INTO orders (id, amount, status) VALUES ($1, $2, 'placed')", order_id, amount)
        await self.producer.send_and_wait("orders", {"type": "OrderPlaced", "id": order_id})
