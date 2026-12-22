-- What someone told us when they started: the interests they picked. What they said they know goes to
-- user_concept_knowledge.
ALTER TABLE users ADD COLUMN onboarded_at TIMESTAMPTZ;

CREATE TABLE user_interests (
    user_id   UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    interest  TEXT NOT NULL,                    -- a slug in onboarding.json
    PRIMARY KEY (user_id, interest)
);
