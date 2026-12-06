from abc import ABC, abstractmethod

from sqlalchemy.orm import Session


class QuoteStore(ABC):
    """The port the domain sees. It names no database."""

    @abstractmethod
    def save(self, total: float) -> None: ...


class SqlQuoteStore(QuoteStore):
    """The adapter. Its writes reach the domain through dispatch."""

    def __init__(self, session: Session) -> None:
        self.session: Session = session

    def save(self, total: float) -> None:
        self.session.add(total)
        self.session.commit()
