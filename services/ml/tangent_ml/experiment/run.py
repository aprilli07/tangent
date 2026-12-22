"""Start, read and stop an experiment.

    python -m tangent_ml.experiment.run start NAME [--kind split] [--readers N] [--days 7] [--same]
    python -m tangent_ml.experiment.run report [NAME]
    python -m tangent_ml.experiment.run stop [--use]

How many readers it needs is fixed at the start, and no result is shown before that many have had their days:
whoever keeps looking and stops at a good moment finds a "win" between two identical orders often enough.
"""

import argparse
from datetime import UTC, datetime, timedelta

import psycopg
from psycopg.rows import namedtuple_row

from ..settings import settings
from .data import load
from .stats import Result, interleaved, split, uneven

# Enough to notice a ranker that is a bit better about 8 (split) or 7 (interleave) times out of 10; see simulate.py.
READERS = {"split": 710, "interleave": 200}


def start(conn: psycopg.Connection, name: str, kind: str, readers: int | None, days: int, same: bool) -> None:
    ranker = None
    if not same:
        row = conn.execute("SELECT max(id) FROM ranker_models WHERE metrics->>'wins' = 'true'").fetchone()
        ranker = row[0]
        if ranker is None:
            raise SystemExit("No ranker has passed `make ranker` yet, so there is nothing to test. "
                             "SAME=1 compares the hand-written order with itself, to test the test.")
    running = conn.execute("SELECT name FROM experiments WHERE stopped_at IS NULL").fetchone()
    if running:
        raise SystemExit(f"'{running[0]}' is still running. Stop it first: make experiment-stop")
    readers = readers or READERS[kind]
    try:
        conn.execute("INSERT INTO experiments (name, kind, ranker_id, readers, days) VALUES (%s, %s, %s, %s, %s)",
                     (name, kind, ranker, readers, days))
    except psycopg.errors.UniqueViolation:
        raise SystemExit(f"There was a '{name}' already. A new test needs a new name.") from None
    b = "the hand-written order again" if same else f"ranker {ranker}"
    how = "both in one list for everyone" if kind == "interleave" else "one for each half of the readers"
    print(f"'{name}' is on: the hand-written order (a) against {b} (b), {how}, "
          f"until {readers} signed-in readers had {days} days.")


def report(conn: psycopg.Connection, name: str | None = None, now: datetime | None = None) -> Result | None:
    """@return the result, or None while there is none"""
    with conn.cursor(row_factory=namedtuple_row) as cur:
        e = cur.execute("SELECT * FROM experiments WHERE %(n)s::text IS NULL OR name = %(n)s ORDER BY id DESC LIMIT 1",
                        {"n": name}).fetchone()
    if e is None:
        print("No such experiment." if name else "No experiment yet.")
        return None
    end = e.stopped_at or now or datetime.now(UTC)
    everyone = load(conn, e.id, e.days, e.ranker_id is not None)
    readers = everyone[:e.readers]
    # One more day, for finishing what was opened last.
    done = sum(r.first + timedelta(days=e.days + 1) <= end for r in readers)
    print(f"'{e.name}' ({e.kind}, ranker {e.ranker_id or 'none: both the same'}), "
          f"{'stopped' if e.stopped_at else 'running'} since {(e.stopped_at or e.started_at):%Y-%m-%d}")
    print(f"readers: {len(readers)} of {e.readers} joined, {done} had their {e.days} days")
    missed, lists = sum(r.without_ranker for r in readers), sum(r.lists for r in readers if r.arm != "a")
    if missed:
        print(f"warning: {missed} of {lists} lists went without the ranker because it couldn't be asked (make ml)")
    if e.kind == "split" and uneven(readers):
        n = sum(r.arm == "b" for r in readers)
        print(f"No result: {len(readers) - n} readers in a and {n} in b is too uneven to be chance. Something is broken.")
        return None
    if done < e.readers:
        print("Stopped too early for a result." if e.stopped_at else "No result until then: looking early finds wins that aren't there.")
        return None

    if e.kind == "split":
        result = split(readers)
        _line("trails finished per reader (decides)", result)
        _line("trails opened per reader", split(readers, "opened"))
    else:
        result = interleaved(readers)
        _line("of opened trails, picked by (decides)", result, share=True)
        _line("of finished trails, picked by", interleaved(readers, "finished"), share=True)
    if not result.enough:
        print("Too few readers to tell.")
    elif result.wins:
        print("b wins.")
    elif result.loses:
        print("a wins.")
    else:
        print("No clear difference. The hand-written order stays.")
    return result


def _line(what: str, r: Result, share: bool = False) -> None:
    if r.enough and share:
        print(f"{what}: a {r.a:.1%}, b {r.b:.1%}, difference {r.low * 100:+.1f} to {r.high * 100:+.1f} points (95%), "
              f"{r.counted} readers")
    elif r.enough:
        print(f"{what}: a {r.a:.2f}, b {r.b:.2f}, difference {r.low:+.2f} to {r.high:+.2f} (95%), {r.counted} readers")
    else:
        print(f"{what}: too few ({r.counted} readers)")


def stop(conn: psycopg.Connection, use: bool) -> None:
    row = conn.execute("SELECT name, ranker_id FROM experiments WHERE stopped_at IS NULL").fetchone()
    if row is None:
        raise SystemExit("No experiment is running.")
    conn.execute("UPDATE experiments SET stopped_at = now() WHERE stopped_at IS NULL")
    result = report(conn, row[0])
    if not use:
        return
    if result and result.wins and row[1]:
        with conn.transaction():
            conn.execute("UPDATE ranker_models SET active = false WHERE active")
            conn.execute("UPDATE ranker_models SET active = true WHERE id = %s", (row[1],))
        print(f"Ranker {row[1]} is on for every signed-in reader.")
    else:
        print("Nothing switched on: the ranker didn't win.")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    s = commands.add_parser("start")
    s.add_argument("name")
    s.add_argument("--kind", choices=list(READERS), default="interleave")
    s.add_argument("--readers", type=int)
    s.add_argument("--days", type=int, default=7)
    s.add_argument("--same", action="store_true")
    commands.add_parser("report").add_argument("name", nargs="?")
    commands.add_parser("stop").add_argument("--use", action="store_true")
    args = parser.parse_args()
    with psycopg.connect(settings.database_url, autocommit=True) as conn:
        if args.command == "start":
            start(conn, args.name, args.kind, args.readers, args.days, args.same)
        elif args.command == "stop":
            stop(conn, args.use)
        else:
            report(conn, args.name)


if __name__ == "__main__":
    main()
