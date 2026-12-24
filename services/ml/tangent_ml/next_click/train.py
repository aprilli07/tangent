"""`make next-click`: train on one month of Wikipedia's clicks, test on the next month and on other topics.

    python -m tangent_ml.next_click.train --before OCT.tsv.gz --after NOV.tsv.gz [--save]

--save writes model.txt and results.json here, if the ranker clearly beats every simple rule.
"""

import argparse
import hashlib
import json
from pathlib import Path

import lightgbm as lgb
import numpy as np
import psycopg

from ..settings import settings
from .data import NEAREST, Lists, build
from .features import NAMES

HERE = Path(__file__).parent
TOP = 10
SEED = 310
SOURCES = 25_000
SHARES = {"train": 0.68, "tune": 0.12, "test": 0.20}

PARAMS = {
    "objective": "lambdarank",
    "metric": "ndcg",
    "eval_at": [TOP],
    "num_leaves": 31,
    "min_data_in_leaf": 200,
    "learning_rate": 0.05,
    "lambda_l2": 5.0,
    "seed": SEED,
    "deterministic": True,
    "force_row_wise": True,
    "num_threads": 4,
    "verbosity": -1,
}


def ndcg(scores: np.ndarray, labels: np.ndarray) -> np.ndarray:
    """NDCG@10 per list. Ties keep the order the lists came in, closest first."""
    discounts = 1 / np.log2(np.arange(TOP) + 2)
    gains = 2.0 ** labels - 1
    order = np.argsort(-scores, axis=1, kind="stable")[:, :TOP]
    got = (np.take_along_axis(gains, order, axis=1) * discounts).sum(axis=1)
    return got / (-np.sort(-gains, axis=1)[:, :TOP] * discounts).sum(axis=1)


def rules(lists: Lists) -> dict[str, np.ndarray]:
    """What could be done without learning. The last is a real opponent: people click what the text mentions."""
    f = {n: lists.x[:, i].reshape(-1, NEAREST).astype(float) for i, n in enumerate(NAMES)}
    closeness = np.clip((f["similarity"] - 0.55) / 0.30, 0, 1)
    return {
        "closest in meaning": f["similarity"],
        "most popular": f["direct"],
        "the API's rule": 4 * closeness * (1 - closeness) * closeness,  # KnowledgeModel.frontier, found by meaning
        "mentioned in the summary, then closest": f["in_source"] + f["in_candidate"] + f["similarity"],
    }


def interval(gain: np.ndarray, seed: int = SEED) -> tuple[float, float]:
    """95% interval of the mean, resampling topics."""
    rng = np.random.default_rng(seed)
    means = [gain[rng.integers(0, len(gain), len(gain))].mean() for _ in range(2000)]
    return tuple(np.percentile(means, [2.5, 97.5]).tolist())


def split(sources: np.ndarray) -> dict[str, np.ndarray]:
    part = np.random.default_rng(SEED + 1).permutation(len(sources)) / len(sources)
    a, b = SHARES["train"], SHARES["train"] + SHARES["tune"]
    return {"train": part < a, "tune": (part >= a) & (part < b), "test": part >= b}


def dataset(lists: Lists, reference: lgb.Dataset | None = None) -> lgb.Dataset:
    return lgb.Dataset(lists.x, lists.labels.ravel(), group=[NEAREST] * len(lists.sources), feature_name=NAMES,
                       reference=reference)


def run(early: Lists, late: Lists, rounds: int = 600) -> tuple[lgb.Booster, dict]:
    parts = split(early.sources)
    clicked = {"train": early.labels.any(axis=1), "tune": early.labels.any(axis=1), "test": late.labels.any(axis=1)}
    train, tune = (early.where(parts[p] & clicked[p]) for p in ("train", "tune"))
    test = late.where(parts["test"] & clicked["test"])
    data = dataset(train)
    model = lgb.train(PARAMS, data, rounds, valid_sets=[dataset(tune, data)],
                      callbacks=[lgb.early_stopping(40, verbose=False)])

    scores = model.predict(test.x).reshape(-1, NEAREST)
    ours = ndcg(scores, test.labels)
    result = {
        "train_topics": len(train.sources), "tune_topics": len(tune.sources), "test_topics": len(test.sources),
        "test_topics_nobody_clicked_from": int((parts["test"] & ~clicked["test"]).sum()),
        "clicked_share_of_candidates": float((test.labels > 0).mean()),
        "trees": model.best_iteration, "ndcg10": float(ours.mean()), "rules": {},
        "first_pick_clicked": float((test.labels[np.arange(len(scores)), scores.argmax(axis=1)] > 0).mean()),
    }
    for name, rule in rules(test).items():
        theirs = ndcg(rule, test.labels)
        low, high = interval(ours - theirs)
        result["rules"][name] = {
            "ndcg10": float(theirs.mean()), "gain_low": low, "gain_high": high,
            "first_pick_clicked": float((test.labels[np.arange(len(rule)), rule.argmax(axis=1)] > 0).mean())}
    result["wins"] = all(r["gain_low"] > 0 for r in result["rules"].values())
    gains = model.feature_importance("gain")
    result["uses"] = {n: round(float(g / gains.sum()), 3) for g, n in sorted(zip(gains, NAMES, strict=True), reverse=True)}
    return model, result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--before", type=Path, required=True, help="the month to learn from")
    parser.add_argument("--after", type=Path, required=True, help="the month to test on")
    parser.add_argument("--save", action="store_true")
    parser.add_argument("--cache", type=Path, default=Path("/tmp"), help="for DuckDB's temporary files and the built lists")
    args = parser.parse_args()

    code = hashlib.sha256(b"".join((HERE / f).read_bytes() for f in ("features.py", "data.py"))).hexdigest()[:8]
    built = args.cache / f"next-click-{args.before.name[:-7]}-{args.after.name[:-7]}-{code}.npz"
    if built.exists():
        print(f"using the lists in {built}")
        z = np.load(built)
        early, late = (Lists(z["sources"], z["candidates"], z["x"], z[m]) for m in ("early", "late"))
    else:
        with psycopg.connect(settings.database_url) as conn:
            early, late = build(conn, args.before, args.after, SOURCES, SEED, args.cache)
        np.savez(built, sources=early.sources, candidates=early.candidates, x=early.x, early=early.labels, late=late.labels)

    model, result = run(early, late)
    print(f"{result['test_topics']} test topics, trained on {result['train_topics']} others; {result['trees']} trees")
    print(f"{'NDCG@10':>9}  {'1st clicked':>11}")
    for name, r in result["rules"].items():
        print(f"{r['ndcg10']:9.3f}  {r['first_pick_clicked']:11.1%}  {name}  "
              f"(ranker is {r['gain_low']:+.3f} to {r['gain_high']:+.3f})")
    print(f"{result['ndcg10']:9.3f}  {result['first_pick_clicked']:11.1%}  ranker")
    print("uses: " + ", ".join(f"{n} {g:.0%}" for n, g in result["uses"].items() if g >= 0.01))
    if args.save and result["wins"]:
        model.save_model(HERE / "model.txt", num_iteration=model.best_iteration)
        (HERE / "results.json").write_text(json.dumps(result | {"before": args.before.name, "after": args.after.name}, indent=2) + "\n")
        print("Saved.")
    elif not result["wins"]:
        print("It does not clearly beat every rule, so it isn't saved.")


if __name__ == "__main__":
    main()
