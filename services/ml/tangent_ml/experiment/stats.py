"""Is b better than a, or could it be luck? Judged by reader: what one person does is alike."""

from dataclasses import dataclass

import numpy as np
from scipy import stats

from .data import Reader

MIN_OPENERS = 20  # interleaving learns only from readers who opened something
MIN_GROUP = 10
MOST = 20  # trails counted per reader, so that one who never stops doesn't decide a test
UNEVEN = 0.001  # chance of a division this lopsided if it works; below it, something is broken


@dataclass(frozen=True)
class Result:
    a: float
    b: float
    low: float  # 95% interval of b - a
    high: float
    counted: int  # readers it is based on
    enough: bool = True

    @property
    def wins(self) -> bool:
        return self.enough and self.low > 0

    @property
    def loses(self) -> bool:
        return self.enough and self.high < 0


def split(readers: list[Reader], what: str = "finished") -> Result:
    """How many trails a reader of each group finished (or opened) from the start screen, on average.

    Everyone who saw it counts, not only those who opened something: a ranker changes who opens, so
    comparing openers would compare different kinds of people. Not the share who finished any: among keen
    readers that is everyone in both groups. Welch's interval.
    """
    groups = [np.array([min(getattr(r, what)["all"], MOST) for r in readers if r.arm == arm], float)
              for arm in ("a", "b")]
    if min(map(len, groups)) < MIN_GROUP:
        return Result(0, 0, -1, 1, len(readers), enough=False)
    (a, va, na), (b, vb, nb) = ((g.mean(), g.var(ddof=1) / len(g), len(g)) for g in groups)
    if va + vb == 0:  # everyone did the same
        return Result(a, b, b - a, b - a, len(readers))
    freedom = (va + vb) ** 2 / (va**2 / (na - 1) + vb**2 / (nb - 1))
    margin = stats.t.ppf(0.975, freedom) * np.sqrt(va + vb)
    return Result(a, b, b - a - margin, b - a + margin, len(readers))


def interleaved(readers: list[Reader], what: str = "opened") -> Result:
    """For each reader, how much of what they opened (or finished) came from each order; then the average."""
    counts = [(getattr(r, what)["a"], getattr(r, what)["b"]) for r in readers]
    shares = np.array([b / (a + b) for a, b in counts if a + b])
    if len(shares) < MIN_OPENERS:
        return Result(0, 0, -1, 1, len(shares), enough=False)
    b = shares.mean()
    margin = 2 * stats.t.ppf(0.975, len(shares) - 1) * shares.std(ddof=1) / np.sqrt(len(shares))
    return Result(1 - b, b, 2 * b - 1 - margin, 2 * b - 1 + margin, len(shares))


def uneven(readers: list[Reader]) -> bool:
    n = sum(r.arm == "b" for r in readers)
    return stats.binomtest(n, len(readers), 0.5).pvalue < UNEVEN if readers else False
