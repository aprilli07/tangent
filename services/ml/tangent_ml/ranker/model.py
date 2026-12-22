"""Training, scoring and the decision whether a ranker is good enough to use."""

from dataclasses import asdict, dataclass

import lightgbm as lgb
import numpy as np

from .data import Shown

# Before this many, a win is mostly luck; see simulate.py. Readers count separately because one keen
# reader's taste is not everyone's.
MIN_LISTS = 200
MIN_READERS = 20
FOLDS = 5
TOP = 10

# Small trees and strong smoothing: there will be hundreds of lists at first, not millions.
PARAMS = {
    "objective": "lambdarank",
    "lambdarank_truncation_level": TOP,
    "num_leaves": 7,
    "min_data_in_leaf": 30,
    "learning_rate": 0.05,
    "lambda_l2": 5.0,
    "seed": 36,
    "deterministic": True,
    "force_row_wise": True,
    "num_threads": 2,
    "verbosity": -1,
}
ROUNDS = 100


def matrix(rows: list[dict[str, float]], names: list[str]) -> np.ndarray:
    """One column per name; a feature a trail doesn't have is NaN, which LightGBM handles as missing."""
    return np.array([[r.get(n, np.nan) for n in names] for r in rows], dtype=float).reshape(len(rows), len(names))


def names_in(lists: list[Shown]) -> list[str]:
    return sorted({n for s in lists for r in s.features for n in r})


def train(lists: list[Shown], names: list[str]) -> lgb.Booster:
    rows = [r for s in lists for r in s.features]
    data = lgb.Dataset(matrix(rows, names), label=[v for s in lists for v in s.labels],
                       group=[len(s.labels) for s in lists], feature_name=names)
    return lgb.train(PARAMS, data, num_boost_round=ROUNDS)


def ndcg(labels_in_order: list[int]) -> float:
    """1 if the most wanted trails come first; each place further down counts for less."""
    gains = 2.0 ** np.array(labels_in_order) - 1
    discounts = 1 / np.log2(np.arange(len(gains)) + 2)
    best = np.sort(gains)[::-1]
    return float((gains * discounts)[:TOP].sum() / (best * discounts)[:TOP].sum())


@dataclass(frozen=True)
class Result:
    lists: int
    readers: int
    by_hand: float  # NDCG@10 of the order people were shown
    ranker: float  # and of the ranker, on readers it was not trained on
    low: float  # 95% interval of the difference
    high: float

    @property
    def enough(self) -> bool:
        return self.lists >= MIN_LISTS and self.readers >= MIN_READERS

    @property
    def wins(self) -> bool:
        return self.enough and self.low > 0

    def as_dict(self) -> dict:
        return asdict(self) | {"enough": self.enough, "wins": self.wins}


def evaluate(lists: list[Shown], seed: int = 36) -> Result:
    """Every list is ordered by a ranker that never saw its reader.

    People open what is on top more, whatever it is, so the order they were shown has a head start. The
    ranker has to win in spite of that.
    """
    rng = np.random.default_rng(seed)
    readers = sorted({s.reader for s in lists})
    if len(readers) < FOLDS:
        raise ValueError(f"Needs at least {FOLDS} readers, has {len(readers)}")
    fold = dict(zip(rng.permutation(readers), np.arange(len(readers)) % FOLDS, strict=True))
    names = names_in(lists)
    before, after = np.zeros(len(lists)), np.zeros(len(lists))
    for k in range(FOLDS):
        model = train([s for s in lists if fold[s.reader] != k], names)
        for i, s in enumerate(lists):
            if fold[s.reader] == k:
                order = np.argsort(-model.predict(matrix(s.features, names)), kind="stable")
                before[i] = ndcg(s.labels)
                after[i] = ndcg([s.labels[j] for j in order])

    # Resample readers, not lists: one reader's lists are alike.
    index = {r: i for i, r in enumerate(readers)}
    who = np.array([index[s.reader] for s in lists])
    gain = np.bincount(who, after - before, len(readers))
    count = np.bincount(who, minlength=len(readers))
    drawn = rng.integers(0, len(readers), (4000, len(readers)))
    means = gain[drawn].sum(axis=1) / count[drawn].sum(axis=1)
    low, high = np.percentile(means, [2.5, 97.5])
    return Result(len(lists), len(readers), float(before.mean()), float(after.mean()), float(low), float(high))
