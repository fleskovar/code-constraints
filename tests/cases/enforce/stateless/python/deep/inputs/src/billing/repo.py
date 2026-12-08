class Repo:
    """Untagged, and it keeps a cache: state that outlives a call."""

    def __init__(self) -> None:
        self.cache: dict[str, int] = {}
