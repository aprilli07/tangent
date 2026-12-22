"""Made-up readers, to check the training and the bar it has to clear: `make ranker-sim`.

Nothing here touches the database, and it says nothing about real people. It answers two questions: does
the bar let a ranker through when readers do have tastes it can learn, and keep it out when they don't?
"""

import argparse

import numpy as np

from .data import FINISHED, IGNORED, OPENED, SAVED, Shown
from .model import evaluate


def readers_lists(count: int, readers: int, taste: float, seed: int) -> list[Shown]:
    """`count` lists that something was opened from.

    What people want is `taste` times a mix of novelty, interest, media and surprise, plus chance. They
    look at lower places less, as real people do.
    """
    rng = np.random.default_rng(seed)
    leaning = rng.normal(0, 0.3, (readers, 4))  # people differ around the common taste
    out: list[Shown] = []
    while len(out) < count:
        who = int(rng.integers(readers))
        seen = int(rng.integers(3, 11))
        x = np.column_stack([rng.beta(5, 2, seen), rng.integers(0, 2, seen), rng.integers(0, 4, seen) / 3,
                             rng.uniform(0.1, 0.6, seen) * 2])
        want = taste * ((x - x.mean(axis=0)) @ (np.array([2.0, 1.0, 0.8, 0.6]) + leaning[who]))
        looked = 1 / (1 + 0.15 * np.arange(seen))
        opened = rng.random(seen) < looked / (1 + np.exp(1.8 - want))
        further = rng.random(seen) < 1 / (1 + np.exp(-want))
        saved = rng.random(seen) < 0.25
        labels = np.where(~opened, IGNORED, np.where(~further, OPENED, np.where(saved, SAVED, FINISHED)))
        if len(set(labels.tolist())) > 1:
            names = ("novelty", "interest", "media_share", "surprise")
            noise = rng.normal(size=(seen, 4))
            rows = [dict(zip(names, map(float, x[i]), strict=True)) | {f"noise{j}": float(noise[i, j]) for j in range(4)}
                    for i in range(seen)]
            out.append(Shown(f"r{who}", rows, labels.tolist()))
    return out


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--runs", type=int, default=10)
    args = parser.parse_args()
    print(f"{'readers want':22} {'lists':>6} {'readers':>8} {'by hand':>8} {'ranker':>8}   lets it through")
    for label, taste in (("nothing in particular", 0.0), ("a little", 1.0), ("clearly", 2.0)):
        for count, readers in ((50, 10), (200, 20), (500, 50), (1500, 100)):
            results = [evaluate(readers_lists(count, readers, taste, seed)) for seed in range(args.runs)]
            hand, ranker = np.mean([r.by_hand for r in results]), np.mean([r.ranker for r in results])
            bar = "too few to judge" if not results[0].enough else f"{sum(r.wins for r in results)} of {args.runs}"
            print(f"{label:22} {count:>6} {readers:>8} {hand:>8.3f} {ranker:>8.3f}   {bar}", flush=True)


if __name__ == "__main__":
    main()
