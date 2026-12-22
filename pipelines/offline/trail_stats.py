"""Completed trails per device, for the 1.10 check (10 people, 3+ trails each), and onboarding (3.2).

Reads user events as JSON lines on stdin; `make trail-stats` pipes them from Postgres. A device is
one anonymous id (apps/mobile/src/store.ts), so a person on two devices counts twice.
"""

import json
import sys
from collections import defaultdict
from statistics import median


def main() -> None:
    completed: dict[str, set[str]] = defaultdict(set)
    started: dict[str, set[str]] = defaultdict(set)
    began: set[str] = set()
    skipped: set[str] = set()
    finished: dict[str, int] = {}  # device -> seconds, the first time
    for line in sys.stdin:
        try:
            e = json.loads(line)
        except ValueError:
            continue
        # once someone signs in, userId is their account and the device moves to props
        props = e.get("props") or {}
        device, trail = props.get("deviceId") or e.get("userId"), e.get("trailId")
        if device and e.get("type") == "onboarding_start":
            began.add(device)
        elif device and e.get("type") == "onboarding_skip":
            skipped.add(device)
        elif device and e.get("type") == "onboarding_complete":
            finished.setdefault(device, props.get("seconds", 0))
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
    line = f"onboarding: {len(began)} started, {len(finished)} finished, {len(skipped - began)} said not now"
    if finished:
        fast = sum(1 for s in finished.values() if s < 120)
        line += f"; median {median(finished.values()):.0f} s, {fast} of {len(finished)} under 2 min"
    print(line)


if __name__ == "__main__":
    main()
