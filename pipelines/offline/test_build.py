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

    weights = dict(
        ((s, d), w) for s, d, w in con.execute("SELECT src, dst, weight FROM edges").fetchall()
    )
    assert weights[("Silk Road", "Caravanserai")] == 0.75
    assert weights[("Silk Road", "Marco Polo")] == 0.25
    assert ("Silk Road", "Obscure Page") not in weights
    assert (tmp_path / "edges.parquet").exists()
