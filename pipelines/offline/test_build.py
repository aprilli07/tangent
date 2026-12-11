import duckdb

import build_clickstream_graph as job

ROWS = [
    ("other-search", "Silk_Road", "external", 900),
    ("Silk_Road", "Caravanserai", "link", 300),
    ("Silk_Road", "Marco_Polo", "link", 100),
    ("Marco_Polo", "Silk_Road", "link", 200),
    ("Caravanserai", "Silk_Road", "link", 50),
    ("Silk_Road", "Obscure_Page", "link", 40),   # dropped: not a top concept
    ("Main_Page", "Silk_Road", "link", 5000),    # Main_Page never becomes a concept
]


def test_build_keeps_top_concepts_and_normalizes_weights(tmp_path, monkeypatch):
    monkeypatch.setattr(job, "DATA", tmp_path)
    tsv = tmp_path / "clicks.tsv"
    tsv.write_text("\n".join("\t".join(map(str, r)) for r in ROWS) + "\n")

    con = duckdb.connect()
    job.build(con, tsv, top_concepts=3, edges_per_node=30)

    titles = [t for (t,) in con.execute("SELECT title FROM concepts ORDER BY inbound_clicks DESC").fetchall()]
    assert titles == ["Silk Road", "Caravanserai", "Marco Polo"]

    weights = {
        (s, d): w for s, d, w in con.execute("SELECT src, dst, weight FROM edges").fetchall()
    }
    assert weights[("Silk Road", "Caravanserai")] == 0.75
    assert weights[("Silk Road", "Marco Polo")] == 0.25
    assert ("Silk Road", "Obscure Page") not in weights
    assert (tmp_path / "edges.parquet").exists()


def test_build_unescapes_quoted_titles_and_records_traffic(tmp_path, monkeypatch):
    monkeypatch.setattr(job, "DATA", tmp_path)
    rows = [
        ("other-search", '"\\"Weird_Al\\"_Yankovic"', "external", 900),
        ("other-empty", '"\\"Weird_Al\\"_Yankovic"', "external", 100),
        ('"\\"Weird_Al\\"_Yankovic"', "Polka", "link", 300),
        ("Polka", '"\\"Weird_Al\\"_Yankovic"', "link", 200),
        ("Peter_Gabriel", "O\\I", "link", 150),  # a literal backslash stays as is
    ]
    tsv = tmp_path / "clicks.tsv"
    tsv.write_text("\n".join("\t".join(map(str, r)) for r in rows) + "\n")
    con = duckdb.connect()
    job.build(con, tsv, top_concepts=10, edges_per_node=30)

    got = {r[0]: r[1:] for r in con.execute(
        "SELECT title, inbound_clicks, in_link, in_direct, out_link FROM concepts").fetchall()}
    assert got['"Weird Al" Yankovic'] == (1200, 200, 100, 300)
    assert "O\\I" in got
    assert con.execute("SELECT count(*) FROM edges WHERE src = '\"Weird Al\" Yankovic' AND dst = 'Polka'"
                       ).fetchone()[0] == 1
