"""Run a source connector.

    python -m tangent_ingest <source> [--limit N] [--rps R] [--restart] [--dry-run] [source options]
    python -m tangent_ingest --list

<source> is a module in tangent_ingest/sources/; `python -m tangent_ingest <source> --help` lists
its options.
"""

import argparse
import asyncio
import importlib
import inspect
import pkgutil
import sys

from . import sources
from .connector import Connector, KafkaSink, PrintSink, run


def available() -> list[str]:
    return sorted(m.name for m in pkgutil.iter_modules(sources.__path__) if not m.name.startswith("_"))


def load(source: str) -> type[Connector]:
    """The one Connector subclass defined in tangent_ingest/sources/<source>.py."""
    if source not in available():
        raise SystemExit(f"unknown source {source!r}; available: {', '.join(available())}")
    module = importlib.import_module(f"{sources.__name__}.{source}")
    found = [c for _, c in inspect.getmembers(module, inspect.isclass)
             if issubclass(c, Connector) and c is not Connector and c.__module__ == module.__name__]
    if len(found) != 1:
        raise SystemExit(f"{module.__name__} should define exactly one Connector, found {len(found)}")
    return found[0]


def main(argv: list[str] | None = None) -> None:
    argv = sys.argv[1:] if argv is None else argv
    if not argv or argv[0] in ("-h", "--help", "--list"):
        print(__doc__ if not argv or argv[0] != "--list" else "\n".join(available()))
        return
    cls = load(argv[0])
    parser = argparse.ArgumentParser(prog=f"python -m tangent_ingest {argv[0]}",
                                     description=inspect.getmodule(cls).__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--limit", type=int, help="stop after this many records (default: all)")
    parser.add_argument("--rps", type=float, help=f"max requests per second (default {cls.rps})")
    parser.add_argument("--restart", action="store_true", help="ignore the checkpoint and start from the top")
    parser.add_argument("--dry-run", action="store_true", help="fetch and print a few, don't produce or checkpoint")
    cls.add_arguments(parser)
    args = parser.parse_args(argv[1:])
    sink = PrintSink() if args.dry_run else KafkaSink()
    asyncio.run(run(cls(args), sink, limit=args.limit, restart=args.restart, save=not args.dry_run, rps=args.rps))


if __name__ == "__main__":
    main()
