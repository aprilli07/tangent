import io
import json

import trail_stats


def test_counts_distinct_completed_trails_per_device(monkeypatch, capsys):
    events = [
        {"userId": "a", "trailId": "t1", "type": "card_view"},
        {"userId": "a", "trailId": "t1", "type": "trail_complete"},
        {"userId": "a", "trailId": "t1", "type": "trail_complete"},  # swiped back and forth: still one
        {"userId": "a", "trailId": "t2", "type": "card_view"},
        {"userId": "b", "trailId": "t3", "type": "trail_complete"},
        {"type": "card_view"},  # pre-1.10 event without ids
    ]
    lines = "\n".join(json.dumps(e) for e in events) + "\nnot json\n"
    monkeypatch.setattr("sys.stdin", io.StringIO(lines))
    trail_stats.main()
    out = capsys.readouterr().out
    rows = {line.split()[0]: line.split()[1:] for line in out.splitlines()[1:] if line.strip() and len(line.split()) == 3}
    assert rows["a"] == ["2", "1"] and rows["b"] == ["1", "1"]
    assert "2 devices; 0 completed 3 or more trails" in out
