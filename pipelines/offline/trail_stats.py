"""Completed trails per device, for the 1.10 check (10 people, 3+ trails each).

Reads user events as JSON lines on stdin; `make trail-stats` pipes them from Redpanda. A device is
one anonymous id (apps/mobile/src/store.ts), so a person on two devices counts twice.
"""

import json
import sys
from collections import defaultdict


def main() -> None:
    completed: dict[str, set[str]] = defaultdict(set)
    started: dict[str, set[str]] = defaultdict(set)
    for line in sys.stdin:
        try:
            e = json.loads(line)
        except ValueError:
            continue
        device, trail = e.get("userId"), e.get("trailId")
        if not device or not trail:
            continue  # events from before 1.10 carry neither
        started[device].add(trail)
        if e.get("type") == "trail_complete":
            completed[device].add(trail)

    rows = sorted(started, key=lambda d: (-len(completed[d]), -len(started[d])))
    print(f"{'device':38} {'started':>8} {'completed':>10}")
    for d in rows:
        print(f"{d:38} {len(started[d]):>8} {len(completed[d]):>10}")
    goal = sum(1 for d in rows if len(completed[d]) >= 3)
    print(f"\n{len(rows)} devices; {goal} completed 3 or more trails (1.10 goal: 10)")


if __name__ == "__main__":
    main()
