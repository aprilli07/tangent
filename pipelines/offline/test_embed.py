import embed_concepts as job


def test_text_and_vector_format():
    assert job.text_for("Silk Road", "A trade network.") == "Silk Road. A trade network."
    assert job.to_pgvector([0.1, -0.25, 1]) == "[0.10000,-0.25000,1.00000]"


def test_stale_rule_covers_missing_changed_and_other_model():
    # The job re-embeds exactly these cases; keep the SQL honest if someone edits it.
    for clause in ("embedding IS NULL", "embedding_model IS DISTINCT FROM", "embedded_at < updated_at",
                   "excluded_reason IS NULL", "summary IS NOT NULL"):
        assert clause in job.STALE


def test_model_matches_schema_dimensions():
    assert job.MODEL == "BAAI/bge-small-en-v1.5" and job.DIM == 384
