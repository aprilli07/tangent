-- Ids of deleted accounts: ours, Supabase's, and the devices only they used. Events received before
-- deleted_at are ignored, so replaying the event log doesn't bring them back, and a sign-in from before
-- it no longer works. The ids are random and mean nothing by themselves; see UserRepository.delete.
CREATE TABLE deleted_ids (
    id         TEXT PRIMARY KEY,
    deleted_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- When the source last confirmed an item. YouTube's data may not be used after 30 days without that.
ALTER TABLE content_items ADD COLUMN refreshed_at TIMESTAMPTZ NOT NULL DEFAULT now();
UPDATE content_items SET refreshed_at = (raw->>'fetched_at')::timestamptz
WHERE source = 'youtube' AND raw->>'fetched_at' IS NOT NULL;
CREATE INDEX content_items_youtube_refreshed ON content_items (refreshed_at) WHERE source = 'youtube';
