-- Search-as-you-type on the start screen: case-insensitive prefix lookup ("leonardo" -> Leonardo da Vinci).
CREATE INDEX concepts_title_lower_prefix ON concepts (lower(title) text_pattern_ops) WHERE excluded_reason IS NULL;
