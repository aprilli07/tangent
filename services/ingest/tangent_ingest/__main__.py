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
import os
import pkgutil
import sys
from pathlib import Path

from . import sources
from .connector import Connector, Fatal, KafkaSink, PrintSink, run

# In the Docker image there is no repo around this; settings come from the environment.
_folders = Path(__file__).resolve().parents
REPO_ENV = _folders[min(3, len(_folders) - 1)] / ".env"


def load_env(path: Path) -> None:
    """Read KEY=value lines from the repo's .env; variables already set win, empty ones are ignored."""
    if not path.exists():
        return
    for line in path.read_text().splitlines():
        name, sep, value = line.strip().partition("=")
        value = value.strip().strip("\"'")
        if sep and value and not name.startswith("#"):
            os.environ.setdefault(name.strip(), value)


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
    load_env(REPO_ENV)
    sink = PrintSink() if args.dry_run else KafkaSink()
    try:
        asyncio.run(run(cls(args), sink, limit=args.limit, restart=args.restart, save=not args.dry_run, rps=args.rps))
    except Fatal as e:
        raise SystemExit(f"{argv[0]}: {e}") from None


if __name__ == "__main__":
    main()
