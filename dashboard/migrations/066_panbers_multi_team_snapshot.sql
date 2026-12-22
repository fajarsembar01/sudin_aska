-- Preserve every collaborating team when a shared assessment is finalized.
ALTER TABLE portal_assessments ADD COLUMN IF NOT EXISTS team_ids_snapshot INTEGER[] NOT NULL DEFAULT '{}';
