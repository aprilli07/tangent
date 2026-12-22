"""`make ranker`: train on what people did, compare with the order they were shown, and keep the result.

    python -m tangent_ml.ranker.train          # compare; saves the ranker, switched off
    python -m tangent_ml.ranker.train --use    # and switch it on, if it wins
    python -m tangent_ml.ranker.train --off    # back to the hand-written order
"""

import argparse
from collections import Counter

import psycopg
from psycopg.types.json import Jsonb

from ..settings import settings
from .data import load, usable
from .model import FOLDS, MIN_LISTS, MIN_READERS, evaluate, names_in, train


def run(conn: psycopg.Connection, use: bool = False) -> bool:
    """@return whether a ranker was switched on"""
    seen = load(conn)
    lists = usable(seen)
    readers = len({s.reader for s in lists})
    labels = Counter(v for s in seen for v in s.labels)
    print(f"{len(seen)} lists seen, {len(lists)} of them opened from, by {readers} readers "
          f"(needed: {MIN_LISTS} and {MIN_READERS})")
    print(f"trails: {labels[0]} passed over, {labels[1]} opened, {labels[2]} finished, {labels[3]} saved from")
    if readers < FOLDS:
        print("Too little to train on yet. The hand-written order stays.")
        return False

    result = evaluate(lists)
    names = names_in(lists)
    model = train(lists, names)
    print(f"NDCG@10, on readers the ranker had not seen: as shown {result.by_hand:.3f}, ranker {result.ranker:.3f}, "
          f"difference {result.low:+.3f} to {result.high:+.3f} (95%)")
    gains = sorted(zip(model.feature_importance("gain"), names, strict=True), reverse=True)
    print("what it uses most: " + ", ".join(n for g, n in gains[:6] if g > 0))
    on = use and result.wins
    with conn.transaction():
        if on:
            conn.execute("UPDATE ranker_models SET active = false WHERE active")
        id_ = conn.execute(
            "INSERT INTO ranker_models (model, features, metrics, active) VALUES (%s, %s, %s, %s) RETURNING id",
            (model.model_to_string(), names, Jsonb(result.as_dict()), on)).fetchone()[0]
    if on:
        print(f"Ranker {id_} is on: start screens use it from their next change.")
    elif result.wins:
        print(f"It wins. Saved as ranker {id_}, off. To switch it on: make ranker USE=1")
    else:
        why = "it does not clearly win" if result.enough else "too little data to tell"
        print(f"Saved as ranker {id_}, off: {why}. The hand-written order stays.")
    return on


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--use", action="store_true")
    parser.add_argument("--off", action="store_true")
    args = parser.parse_args()
    with psycopg.connect(settings.database_url, autocommit=True) as conn:
        if args.off:
            n = conn.execute("UPDATE ranker_models SET active = false WHERE active").rowcount
            print("Switched off." if n else "No ranker was on.")
        else:
            run(conn, args.use)


if __name__ == "__main__":
    main()
