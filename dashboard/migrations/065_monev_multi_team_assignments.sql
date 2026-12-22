-- Keep existing assignments while allowing several teams per school/period.
-- Run in one transaction, also when called outside schema initialization.
LOCK TABLE monev_bos_assignments IN SHARE ROW EXCLUSIVE MODE;

DO $$
DECLARE
    old_rule RECORD;
BEGIN
    -- Older databases may use PostgreSQL's default name (_key), _uniq,
    -- or a manually assigned name. Match the columns rather than the name.
    FOR old_rule IN
        SELECT c.conname
        FROM pg_constraint c
        WHERE c.conrelid = 'monev_bos_assignments'::regclass
          AND c.contype = 'u'
          AND (
              SELECT array_agg(a.attname::text ORDER BY a.attname)
              FROM unnest(c.conkey) AS key(attnum)
              JOIN pg_attribute a ON a.attrelid = c.conrelid AND a.attnum = key.attnum
          ) = ARRAY['period_id', 'school_id']::text[]
    LOOP
        EXECUTE format('ALTER TABLE monev_bos_assignments DROP CONSTRAINT %I', old_rule.conname);
    END LOOP;

    -- Standalone unique indexes enforce the same obsolete restriction.
    FOR old_rule IN
        SELECT ns.nspname, idx.relname
        FROM pg_index i
        JOIN pg_class idx ON idx.oid = i.indexrelid
        JOIN pg_namespace ns ON ns.oid = idx.relnamespace
        WHERE i.indrelid = 'monev_bos_assignments'::regclass
          AND i.indisunique AND NOT i.indisprimary
          AND NOT EXISTS (SELECT 1 FROM pg_constraint c WHERE c.conindid = i.indexrelid)
          AND (
              SELECT array_agg(a.attname::text ORDER BY a.attname)
              FROM unnest(i.indkey) WITH ORDINALITY AS key(attnum, position)
              LEFT JOIN pg_attribute a ON a.attrelid = i.indrelid AND a.attnum = key.attnum
              WHERE key.position <= i.indnkeyatts
          ) = ARRAY['period_id', 'school_id']::text[]
    LOOP
        EXECUTE format('DROP INDEX %I.%I', old_rule.nspname, old_rule.relname);
    END LOOP;
END $$;

CREATE UNIQUE INDEX IF NOT EXISTS idx_monev_bos_assignments_team_school_period
    ON monev_bos_assignments (team_id, school_id, period_id);
CREATE INDEX IF NOT EXISTS idx_monev_bos_assignments_school_period
    ON monev_bos_assignments (school_id, period_id);
