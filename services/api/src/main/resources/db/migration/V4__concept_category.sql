-- Wikipedia's one-line description ("2008 studio album by Taylor Swift") and the category read
-- from it ("album"). Trail scoring penalizes consecutive steps of the same category, which is
-- how Taylor Swift -> album -> album -> album and sultan -> sultan -> sultan chains are broken up.
-- The loader writes short_description; `make hygiene` derives category.
ALTER TABLE concepts
    ADD COLUMN short_description TEXT,
    ADD COLUMN category          TEXT;
