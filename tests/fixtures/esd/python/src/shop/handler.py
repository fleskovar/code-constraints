import asyncio


class PlaceOrder: ...
class Receipt: ...
class Order:
    def __init__(self) -> None:
        self.lines: list["Line"] = []
        self.total: float = 0.0
        self.id: str = ""
class Line:
    price: float = 0.0
class OrderPlaced:
    def __init__(self, id: str) -> None:
        self.id = id
class Factory:
    def create(self, cmd: PlaceOrder) -> Order: ...
class Pricing:
    def price(self, line: Line) -> float:
        return line.price * 1.2
class Gateway:
    async def charge(self, total: float) -> Receipt: ...
class Inventory:
    async def reserve(self, lines: list[Line]) -> None: ...
class Db:
    def transaction(self): ...
    async def save(self, order: Order) -> None: ...
class Bus:
    async def publish(self, event: OrderPlaced) -> None: ...


class OrderHandler:
    def __init__(self, factory: Factory, pricing: Pricing, gateway: Gateway,
                 inventory: Inventory, db: Db, bus: Bus) -> None:
        self.factory = factory
        self.pricing = pricing
        self.gateway = gateway
        self.inventory = inventory
        self.db = db
        self.bus = bus
        self.processed = 0

    async def handle(self, cmd: PlaceOrder) -> Receipt:
        order = self.factory.create(cmd)
        for line in order.lines:
            line.price = self.pricing.price(line)
        charge = asyncio.create_task(self.gateway.charge(order.total))
        await self.inventory.reserve(order.lines)
        receipt = await charge
        async with self.db.transaction():
            await self.db.save(order)
        await self.bus.publish(OrderPlaced(order.id))
        self.processed += 1
        return receipt
