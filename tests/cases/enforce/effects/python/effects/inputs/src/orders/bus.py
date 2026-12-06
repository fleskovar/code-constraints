class Bus:
    """A thin client over the message broker. Its body is not analysed: the
    project's effects.yaml says what `publish` does."""

    def publish(self, topic: str, payload: dict) -> None: ...
