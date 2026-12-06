import random

from cdec_rules import pure


def _square(x: float) -> float:
    return x * x


@pure
def norm(xs: list[float]) -> float:
    """Builtins and project functions with no effects. Silent."""
    return sum(_square(x) for x in xs) ** 0.5


@pure
def jitter(x: float) -> float:
    """Randomness is non-determinism: N."""
    return x + random.random()


@pure
def scale(xs: list[float], k: float) -> list[float]:
    """Changes the caller's list: M on the parameter."""
    for i in range(len(xs)):
        xs[i] = xs[i] * k
    return xs


@pure
def apply(fn, x: float) -> float:
    """Calls something the analysis cannot see. `@no_side_effects` would let
    this pass; `@pure` requires proof, so an unknown call fails it."""
    return fn(x)
