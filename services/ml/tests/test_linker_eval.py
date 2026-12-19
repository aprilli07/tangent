import json

import openpyxl
import pytest

from tangent_ml.linker import evalset
from tangent_ml.linker.evalset import Labelled, parse_right, score


def test_parse_right():
    assert parse_right(None) is None
    assert parse_right("  ") is None
    assert parse_right("none") == set()
    assert parse_right("X") == set()
    assert parse_right("ac") == {0, 2}
    assert parse_right("A, C") == {0, 2}
    with pytest.raises(ValueError):
        parse_right("AF")
    with pytest.raises(ValueError):
        parse_right("yes")


def test_score_precision_and_recall():
    labelled = [
        Labelled("youtube", "v1", judged={1, 2, 3, 4, 5}, right={1, 2}),
        Labelled("met", "m1", judged={6, 7, 8}, right={6}),
        Labelled("met", "m2", judged={9}, right=set()),
    ]
    picks = {("youtube", "v1"): {1, 3, 99}, ("met", "m1"): {6}}
    by = score(labelled, picks)
    assert (by["all"].picks, by["all"].right_picks, by["all"].unjudged_picks) == (3, 2, 1)
    assert by["all"].precision == pytest.approx(2 / 3)
    assert by["all"].recall == pytest.approx(2 / 3)  # found 1 and 6, missed 2
    assert by["met"].precision == 1 and by["met"].items == 2 and by["met"].linked_items == 1
    assert by["youtube"].recall == 0.5


def test_sheet_to_labels(tmp_path, monkeypatch):
    items = [{"source": "met", "external_id": str(n),
              "options": [{"concept_id": 10 * n + k, "title": f"T{n}{k}"} for k in range(5)]} for n in range(3)]
    (tmp_path / "items.jsonl").write_text("".join(json.dumps(i) + "\n" for i in items))
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Label"
    ws.append(["#"] * 11)
    for n, right in enumerate(["BD", "none", None]):
        ws.append([n, "met", "x", "y", "a", "b", "c", "d", "e", right, None])
    wb.save(tmp_path / "labels.xlsx")
    for name, file in [("ITEMS", "items.jsonl"), ("SHEET", "labels.xlsx"), ("LABELS", "labels.csv")]:
        monkeypatch.setattr(evalset, name, tmp_path / file)
    evalset.sheet_to_labels()
    labelled = {i.external_id: i for i in evalset.read_labels()}
    assert set(labelled) == {"0", "1"}  # the blank row isn't labelled yet
    assert labelled["0"].right == {1, 3} and labelled["0"].judged == {0, 1, 2, 3, 4}
    assert labelled["1"].right == set()
