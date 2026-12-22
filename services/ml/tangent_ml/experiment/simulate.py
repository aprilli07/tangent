"""Made-up readers, to check the experiments themselves: `make experiment-sim`.

Nothing here touches the database, and it says nothing about real people: how much better b is, is
decided below. It answers: does a test stay quiet when both orders are equally good, and how many readers
does it take to notice that one is better?
"""

import argparse
from collections import Counter
from dataclasses import replace

import numpy as np

from .data import Reader
from .stats import interleaved, split

SHOWN = 10
TRAILS = 40  # to choose from


def _mix(a: list[int], b: list[int], rng: np.random.Generator) -> list[tuple[int, str]]:
    """Experiment.interleave in services/api, for trails that don't overlap."""
    out: list[tuple[int, str]] = []
    shown: set[int] = set()
    while len(out) < SHOWN:
        for by in ("ab", "ba")[rng.integers(2)]:
            t = next(t for t in (a if by == "a" else b) if t not in shown)
            shown.add(t)
            out.append((t, by))
    return out


def reader(kind: str, arm: str, better: float, rng: np.random.Generator) -> Reader:
    """Someone who sees one to five lists. Each order puts what they want first, but guesses at it:
    `better` is how much more of their taste b knows than a, from 0 to 1."""
    out = Reader(arm=arm if kind == "split" else None)
    keen = rng.normal(-3.4, 0.8)  # some people open little, whatever they see
    for _ in range(rng.integers(1, 6)):
        want = rng.normal(size=TRAILS)
        guesses = rng.normal(size=(2, TRAILS))
        a = np.argsort(-(0.3 * want + guesses[0]))
        b = np.argsort(-((0.3 + better) * want + guesses[1]))
        if kind == "split":
            order = [(t, None) for t in (a if arm == "a" else b)[:SHOWN]]
        else:
            order = _mix(a.tolist(), b.tolist(), rng)
        for place, (t, by) in enumerate(order):
            looks = rng.random() < 1 / (1 + 0.15 * place)
            if looks and rng.random() < 1 / (1 + np.exp(-(keen + want[t]))):
                finished = rng.random() < 1 / (1 + np.exp(-(want[t] - 0.3)))
                for k in ("all", by) if by else ("all",):
                    out.opened[k] += 1
                    out.finished[k] += int(finished)
    return out


def population(kind: str, better: float, size: int, seed: int) -> dict[str, list[Reader]]:
    rng = np.random.default_rng(seed)
    people = {arm: [reader(kind, arm, better, rng) for _ in range(size)] for arm in ("a", "b")}
    if better == 0:  # exactly the same, not just up to chance: everyone once on each side
        everyone = people["a"] + people["b"]
        people = {"a": [replace(r, arm=r.arm and "a") for r in everyone], "b": [_swapped(r) for r in everyone]}
    return people


def _swapped(r: Reader) -> Reader:
    other = {"a": "b", "b": "a", "all": "all"}
    opened, finished = (Counter({other[k]: n for k, n in c.items()}) for c in (r.opened, r.finished))
    return replace(r, arm=r.arm and "b", opened=opened, finished=finished)


def _draw(people: dict[str, list[Reader]], readers: int, rng: np.random.Generator) -> list[Reader]:
    arms = np.where(rng.random(readers) < 0.5, "a", "b")  # hashing doesn't make the groups exactly equal
    return [people[arm][rng.integers(len(people[arm]))] for arm in arms]


def outcomes(kind: str, people: dict[str, list[Reader]], readers: int, runs: int, seed: int) -> Counter:
    """How `runs` tests end, each with other readers from these people."""
    rng = np.random.default_rng(seed)
    judge = split if kind == "split" else interleaved
    ends: Counter = Counter()
    for _ in range(runs):
        r = judge(_draw(people, readers, rng))
        ends["too few" if not r.enough else "b" if r.wins else "a" if r.loses else "no difference"] += 1
    return ends


def peeking(kind: str, people: dict[str, list[Reader]], readers: int, every: int, runs: int, seed: int) -> float:
    """How often someone who looks after every few readers sees a winner at least once."""
    rng = np.random.default_rng(seed)
    judge = split if kind == "split" else interleaved
    found = 0
    for _ in range(runs):
        drawn = _draw(people, readers, rng)
        looks = (judge(drawn[:n]) for n in range(every, readers + 1, every))
        found += any(r.wins or r.loses for r in looks)
    return found / runs


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--runs", type=int, default=1000)
    args = parser.parse_args()
    print(f"{'b is':14} {'test':11} {'readers':>7}   {'says b':>7} {'says a':>7} {'too few':>8}   (of {args.runs} tests)")
    for label, better in (("the same", 0.0), ("a bit better", 0.3), ("much better", 1.0)):
        for kind in ("split", "interleave"):
            people = population(kind, better, 4000, seed=37)
            if kind == "split":
                rates = [np.mean([r.finished["all"] for r in people[arm]]) for arm in ("a", "b")]
                print(f"{label}: these readers finish {rates[0]:.2f} trails on average with a, {rates[1]:.2f} with b")
            for readers in (20, 50, 100, 200, 710):
                ends = outcomes(kind, people, readers, args.runs, seed=readers)
                print(f"{label:14} {kind:11} {readers:>7}   {ends['b'] / args.runs:>7.1%} {ends['a'] / args.runs:>7.1%} "
                      f"{ends['too few'] / args.runs:>8.1%}", flush=True)
            if better == 0:
                share = peeking(kind, people, 200, 10, args.runs, seed=1)
                print(f"{label:14} {kind:11} {200:>7}   {share:.1%} find a winner if someone looks after every 10 readers")


if __name__ == "__main__":
    main()
