"""The linker's eval set (plan 2.6): 300 stored items, each with up to five candidate concepts that a
person marks right or wrong, then precision and recall of the current linker against those labels.

    make linker-evalset   # sample items → evals/entity_linking/items-2.6.jsonl + labels-2.6.xlsx to fill in
    make linker-eval      # read the filled sheet → labels-2.6.csv, re-run the linker, write results-2.6.md

The options mix the linker's picks with near misses, shuffled and unmarked, so a labeller can't tell
which the linker chose. Recall is measured against the right options plus topics the labeller added,
so it misses right topics nobody thought of: read it as an upper bound.

Only ids and concept titles go into git. Item titles and descriptions stay in the database and the
git-ignored sheet: YouTube's terms allow keeping its data about 30 days, refreshed.
"""

import argparse
import csv
import io
import json
import math
import random
import re
import string
from collections import defaultdict
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import quote

import psycopg

from ..settings import settings

EVAL_DIR = Path(__file__).resolve().parents[4] / "evals" / "entity_linking"
ITEMS = EVAL_DIR / "items-2.6.jsonl"
SHEET = EVAL_DIR / "labels-2.6.xlsx"
SHEET_CSV = EVAL_DIR / "labels-2.6-to-fill.csv"  # the same sheet as CSV, for those who prefer it
CSV_HEAD = ["#", "Source", "Item", "About", *string.ascii_uppercase[:5], "Right", "Missing topic", "Item link",
            *[f"{ch} link" for ch in string.ascii_uppercase[:5]]]
LABELS = EVAL_DIR / "labels-2.6.csv"
RESULTS = EVAL_DIR / "results-2.6.md"
PER_SOURCE = {"youtube": 120, "openalex": 80, "met": 50, "smithsonian": 50}
OPTIONS = 5
LETTERS = string.ascii_uppercase[:OPTIONS]
NONE_WORDS = {"none", "no", "x", "-", "0", "n"}


def parse_right(cell) -> set[int] | None:
    """The labeller's answer → indexes of the right options; None if left blank (not labelled yet)."""
    text = str(cell or "").strip()
    if not text:
        return None
    if text.lower() in NONE_WORDS:
        return set()
    letters = re.sub(r"[\s,;/]+", "", text.upper())
    if not letters or any(ch not in LETTERS for ch in letters):
        raise ValueError(f"expected letters {LETTERS[0]}–{LETTERS[-1]} or 'none', got {text!r}")
    return {LETTERS.index(ch) for ch in letters}


@dataclass
class Counts:
    picks: int = 0  # links the linker made on labelled items
    right_picks: int = 0
    unjudged_picks: int = 0  # picks that weren't among the options (the linker changed since labelling)
    relevant: int = 0  # right topics per labels
    found: int = 0  # of those, how many the linker picked
    items: int = 0
    linked_items: int = 0

    def add(self, picks: set[int], right: set[int], judged: set[int]) -> None:
        self.items += 1
        self.linked_items += bool(picks)
        self.picks += len(picks & judged)
        self.unjudged_picks += len(picks - judged)
        self.right_picks += len(picks & right)
        self.relevant += len(right)
        self.found += len(picks & right)

    @property
    def precision(self) -> float:
        return self.right_picks / self.picks if self.picks else float("nan")

    @property
    def recall(self) -> float:
        return self.found / self.relevant if self.relevant else float("nan")


@dataclass
class Labelled:
    source: str
    external_id: str
    judged: set[int] = field(default_factory=set)  # concept ids offered (and added) with a verdict
    right: set[int] = field(default_factory=set)


def score(labelled: list[Labelled], picks: dict[tuple[str, str], set[int]]) -> dict[str, Counts]:
    by = defaultdict(Counts)
    for item in labelled:
        mine = picks.get((item.source, item.external_id), set())
        for key in (item.source, "all"):
            by[key].add(mine, item.right, item.judged)
    return dict(by)


def wiki_url(title: str) -> str:
    return "https://en.wikipedia.org/wiki/" + quote(title.replace(" ", "_"))


def short(text: str | None, n: int = 240) -> str:
    text = re.sub(r"https?://\S+", "", text or "")
    text = re.sub(r"\s+", " ", text).strip()
    return text if len(text) <= n else text[: n - 1].rsplit(" ", 1)[0] + "…"


def linker_parts(conn):
    from . import branding as branding_mod
    from . import index as index_mod
    from .encoder import load_encoder
    index = index_mod.load(conn)
    return index, branding_mod.load(conn, index), load_encoder()


def run_linker(rows, index, branding, encode):
    """Stored raw nodes → (items, decisions, scored candidates) from the current linker."""
    from .link import decide, item_from_node, scored
    items = [item_from_node(r) for r in rows]
    for item in items:
        item.branding = branding.get(item.publisher, set())
    vectors = encode([i.embedding_text() for i in items])
    return [(item, decide(item, v, index), scored(item, v, index)) for item, v in zip(items, vectors)]


def build(seed: int) -> None:
    import openpyxl
    from openpyxl.styles import Alignment, Font, PatternFill
    if ITEMS.exists():
        raise SystemExit(f"{ITEMS} exists: delete it (and the labels) to sample a new set")
    rng = random.Random(seed)
    with psycopg.connect(settings.database_url) as conn:
        index, branding, encode = linker_parts(conn)
        conn.execute("SELECT setseed(%s)", (seed / 1000,))
        rows = []
        for source, n in PER_SOURCE.items():
            rows += [r[0] for r in conn.execute(
                "SELECT raw FROM content_items WHERE source = %s ORDER BY random() LIMIT %s", (source, n))]
    out, sheet_rows = [], []
    for item, decision, cands in run_linker(rows, index, branding, encode):
        chosen = [link.concept_id for link in decision.links]
        others = [int(index.ids[c.row]) for c in sorted(cands, key=lambda c: -c.similarity)
                  if int(index.ids[c.row]) not in chosen]
        ids = chosen + others[: OPTIONS - len(chosen)]
        rng.shuffle(ids)
        titles = {int(index.ids[c.row]): index.titles[c.row] for c in cands}
        out.append({"source": item.source, "external_id": item.external_id,
                    "options": [{"concept_id": i, "title": titles[i]} for i in ids]})
        sheet_rows.append((item, [titles[i] for i in ids]))
    order = list(range(len(out)))
    rng.shuffle(order)  # mix sources, so the sheet isn't 120 videos in a row
    out = [out[i] for i in order]
    sheet_rows = [sheet_rows[i] for i in order]
    EVAL_DIR.mkdir(parents=True, exist_ok=True)
    ITEMS.write_text("".join(json.dumps(o) + "\n" for o in out))

    with psycopg.connect(settings.database_url) as conn:
        urls = dict(conn.execute(
            "SELECT source || ':' || external_id, url FROM content_items WHERE (source, external_id) IN "
            "(SELECT * FROM unnest(%s::text[], %s::text[]))",
            ([o["source"] for o in out], [o["external_id"] for o in out])).fetchall())
    wb = openpyxl.Workbook()
    how = wb.active
    how.title = "How to label"
    for line in [
        "For each item, which topics is it actually about?",
        "",
        "Type the letters of the right topics in the yellow 'Right' column, e.g. AC. Type none if no option fits.",
        "A topic is right if a curious reader of that Wikipedia article would want to see this item: the item is",
        "about it, shows it, or is by that person. A passing mention or a similar-sounding name doesn't count.",
        "Click a title to open the item; click a topic to open its Wikipedia page when unsure.",
        "",
        "Optional: if an obvious topic is missing, type its Wikipedia title in 'Missing topic' (one is plenty).",
        "Leave 'Right' blank on items you haven't done: you can stop and come back, and partial sheets still score.",
    ]:
        how.append([line])
    how.column_dimensions["A"].width = 110
    ws = wb.create_sheet("Label")
    head = ["#", "Source", "Item (click to open)", "About", *LETTERS, "Right", "Missing topic"]
    ws.append(head)
    for cell in ws[1]:
        cell.font = Font(bold=True)
    yellow = PatternFill("solid", start_color="FFF2CC")
    for n, (item, titles) in enumerate(sheet_rows, 1):
        ws.append([n, item.source, item.title, short(item.description or item.text),
                   *titles, *[""] * (OPTIONS - len(titles)), "", ""])
        row = ws.max_row
        if url := urls.get(f"{item.source}:{item.external_id}"):
            ws.cell(row, 3).hyperlink = url
            ws.cell(row, 3).font = Font(color="0563C1", underline="single")
        for k, title in enumerate(titles):
            c = ws.cell(row, 5 + k)
            c.hyperlink = wiki_url(title)
            c.font = Font(color="0563C1", underline="single")
        ws.cell(row, 5 + OPTIONS).fill = yellow
    for col, width in zip("ABCDEFGHIJK", [5, 12, 45, 50, 22, 22, 22, 22, 22, 9, 24]):
        ws.column_dimensions[col].width = width
    for row in ws.iter_rows(min_row=2):
        for cell in row:
            cell.alignment = Alignment(wrap_text=True, vertical="top")
    ws.freeze_panes = "E2"
    wb.active = 1
    wb.save(SHEET)
    export_csv()
    print(f"{len(out)} items → {ITEMS.relative_to(EVAL_DIR.parents[1])}, sheet {SHEET.relative_to(EVAL_DIR.parents[1])}")


def export_csv() -> None:
    """The xlsx sheet → the same rows as CSV, links spelled out in extra columns."""
    import openpyxl
    ws = openpyxl.load_workbook(SHEET)["Label"]
    with SHEET_CSV.open("w", newline="", encoding="utf-8-sig") as f:  # the BOM makes Excel read UTF-8
        w = csv.writer(f)
        w.writerow(CSV_HEAD)
        for row in ws.iter_rows(min_row=2):
            links = [row[2].hyperlink, *(row[4 + k].hyperlink for k in range(OPTIONS))]
            w.writerow([c.value or "" for c in row[: 6 + OPTIONS]] + [h.target if h else "" for h in links])


def read_csv(path: Path) -> list[list[str]]:
    raw = path.read_bytes()
    for encoding in ("utf-8-sig", "cp1252", "mac_roman"):  # Excel saves "CSV" in the old encodings
        try:
            text = raw.decode(encoding)
            break
        except UnicodeDecodeError:
            continue
    return list(csv.reader(io.StringIO(text)))[1:]


def filled_rows() -> list:
    """Rows of whichever sheet was saved last, the xlsx or the CSV."""
    sheets = [p for p in (SHEET, SHEET_CSV) if p.exists()]
    if not sheets:
        raise SystemExit("no labels sheet found")
    latest = max(sheets, key=lambda p: p.stat().st_mtime)
    if latest.suffix == ".csv":
        return read_csv(latest)
    import openpyxl
    return list(openpyxl.load_workbook(latest, read_only=True)["Label"].iter_rows(min_row=2, values_only=True))


def sheet_to_labels() -> None:
    """The filled sheet → labels-2.6.csv (ids and titles only, safe to commit)."""
    items = [json.loads(line) for line in ITEMS.read_text().splitlines()]
    # Rows are matched by their # so a sorted or filtered sheet still lines up.
    by_number = {}
    for row in filled_rows():
        if row and str(row[0] or "").strip().isdigit():
            by_number[int(str(row[0]).strip())] = row
    rows = [by_number.get(n, [""] * (6 + OPTIONS)) for n in range(1, len(items) + 1)]
    out, missing_titles, problems = [], [], []
    for n, (item, row) in enumerate(zip(items, rows), 1):
        try:
            right = parse_right(row[4 + OPTIONS])
        except ValueError as e:
            problems.append(f"row {n}: {e}")
            continue
        if right is None:
            continue
        if any(k >= len(item["options"]) for k in right):
            problems.append(f"row {n}: a letter past the last option")
            continue
        for k, opt in enumerate(item["options"]):
            out.append([item["source"], item["external_id"], opt["concept_id"], opt["title"], int(k in right), "option"])
        if extra := str(row[5 + OPTIONS] or "").strip():
            missing_titles.append((item, extra))
    if problems:
        raise SystemExit("Fix these in the sheet, then run again:\n  " + "\n  ".join(problems))
    with (psycopg.connect(settings.database_url) if missing_titles else _nothing()) as conn:
        for item, title in missing_titles:
            hit = conn.execute(
                "SELECT id, title FROM concepts WHERE excluded_reason IS NULL AND lower(title) = lower(%s)",
                (title.replace("_", " "),)).fetchone()
            # A topic not in the concept index can't be linked; keep it, unscored, for the record.
            out.append([item["source"], item["external_id"], hit[0] if hit else "", hit[1] if hit else title, 1,
                        "added" if hit else "added-not-in-index"])
    with LABELS.open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["source", "external_id", "concept_id", "title", "right", "kind"])
        w.writerows(out)


@contextmanager
def _nothing():
    yield None


def read_labels() -> list[Labelled]:
    by: dict[tuple[str, str], Labelled] = {}
    with LABELS.open() as f:
        for r in csv.DictReader(f):
            if not r["concept_id"]:
                continue
            item = by.setdefault((r["source"], r["external_id"]), Labelled(r["source"], r["external_id"]))
            cid = int(r["concept_id"])
            item.judged.add(cid)
            if r["right"] == "1":
                item.right.add(cid)
    return list(by.values())


def fmt(x: float) -> str:
    return "–" if math.isnan(x) else f"{x:.2f}"


def table(by: dict[str, Counts]) -> list[str]:
    lines = ["| Source | Items | With a link | Links | Precision | Recall |", "|---|---|---|---|---|---|"]
    for key in [*sorted(k for k in by if k != "all"), "all"]:
        c = by[key]
        lines.append(f"| {'**all**' if key == 'all' else key} | {c.items} | {c.linked_items} | {c.picks} | "
                     f"{fmt(c.precision)} | {fmt(c.recall)} |")
    return lines


def ask_llm(items, decisions, max_usd: float):
    """Run the LLM step over the decisions in place, in chunks, stopping before max_usd is passed."""
    import asyncio

    import httpx

    from ..bridges import OpenRouter
    from .llm import LlmLinker
    from .worker import ask_llm as ask

    with psycopg.connect(settings.database_url) as conn:
        descriptions = dict(conn.execute(
            "SELECT id, short_description FROM concepts WHERE excluded_reason IS NULL").fetchall())

    async def run():
        async with httpx.AsyncClient(timeout=60) as client:
            llm = LlmLinker(OpenRouter(client, settings.openrouter_api_key, settings.llm_model,
                                       settings.llm_max_concurrency), descriptions)
            chunk = 50
            for start in range(0, len(items), chunk):
                # A chunk costs about 50 × $0.00003; stop early rather than pass the cap.
                if float(llm.cost) + 0.005 > max_usd:
                    raise SystemExit(f"stopping: ${llm.cost:.4f} spent, cap ${max_usd}")
                await ask(llm, items[start:start + chunk], decisions[start:start + chunk])
            return llm

    llm = asyncio.run(run())
    return llm


def evaluate(use_llm: bool = False, max_usd: float = 0.05) -> None:
    from .worker import LINKER_VERSION
    sheets = [p.stat().st_mtime for p in (SHEET, SHEET_CSV) if p.exists()]
    if sheets and (not LABELS.exists() or max(sheets) > LABELS.stat().st_mtime):
        sheet_to_labels()
    labelled = read_labels()
    if not labelled:
        raise SystemExit("no labelled items yet: fill in the 'Right' column of the sheet")
    keys = [(i.source, i.external_id) for i in labelled]
    with psycopg.connect(settings.database_url) as conn:
        index, branding, encode = linker_parts(conn)
        rows = [r[0] for r in conn.execute(
            "SELECT raw FROM content_items WHERE (source, external_id) IN "
            "(SELECT * FROM unnest(%s::text[], %s::text[]))", ([k[0] for k in keys], [k[1] for k in keys]))]
    results = run_linker(rows, index, branding, encode)
    items, decisions = [r[0] for r in results], [r[1] for r in results]

    def picks():
        return {(i.source, i.external_id): {link.concept_id for link in d.links} for i, d in zip(items, decisions)}

    runs = [("Rules only", picks())]
    llm = None
    if use_llm:
        llm = ask_llm(items, decisions, max_usd)
        runs.append((f"Rules + LLM ({settings.llm_model})", picks()))
    gone = len(keys) - len(items)
    present = [i for i in labelled if (i.source, i.external_id) in runs[0][1]]
    # Thresholds were set on the even half of the items in key order: the odd half is the honest check.
    held_out = sorted(present, key=lambda i: (i.source, i.external_id))[1::2]
    lines = [f"# Entity linker eval ({LINKER_VERSION})", "",
             f"{len(present)} hand-labelled items (`labels-2.6.csv`); linker re-run on them. Recall counts only "
             + "right topics among the options or added by the labeller, so it's an upper bound."]
    for name, p in runs:
        by = score(present, p)
        held = score(held_out, p)["all"]
        lines += ["", f"## {name}", "", *table(by), "",
                  (f"Held-out half ({held.items} items the thresholds weren't set on): "
                   f"precision {fmt(held.precision)}, recall {fmt(held.recall)}.")]
        if by["all"].unjudged_picks:
            lines.append(f"{by['all'].unjudged_picks} links weren't among the labelled options: not counted.")
    if llm:
        lines += ["", f"LLM: {llm.calls} calls, {llm.failed} failed, ${llm.cost:.4f}."]
    if gone:
        lines += ["", f"{gone} labelled items are no longer stored (e.g. removed by `make youtube-refresh`)."]
    RESULTS.write_text("\n".join(lines) + "\n")
    print("\n".join(lines))


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("command", choices=["build", "score", "csv"])
    p.add_argument("--seed", type=int, default=26)
    p.add_argument("--llm", action="store_true", help="also score with the LLM step (spends OpenRouter credit)")
    p.add_argument("--max-usd", type=float, default=0.05, help="stop the LLM step before spending more")
    args = p.parse_args()
    {"build": lambda: build(args.seed), "score": lambda: evaluate(args.llm, args.max_usd),
     "csv": export_csv}[args.command]()


if __name__ == "__main__":
    main()
