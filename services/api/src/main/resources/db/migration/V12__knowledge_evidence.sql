-- Why we think someone knows a concept: the last time each kind of thing happened. p_known in
-- user_concept_knowledge is worked out from these rows, so events can arrive in any order, or twice.
CREATE TABLE user_concept_evidence (
    user_id     UUID   NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    concept_id  BIGINT NOT NULL REFERENCES concepts(id) ON DELETE CASCADE,
    kind        TEXT   NOT NULL
                CHECK (kind IN ('says_known', 'says_new', 'viewed', 'skipped', 'finished', 'read')),
    at          TIMESTAMPTZ NOT NULL,
    PRIMARY KEY (user_id, concept_id, kind)
);

-- Until now the only sources were onboarding and "Know it": what people said.
INSERT INTO user_concept_evidence (user_id, concept_id, kind, at)
SELECT user_id, concept_id, CASE WHEN p_known >= 0.5 THEN 'says_known' ELSE 'says_new' END, updated_at
FROM user_concept_knowledge;
