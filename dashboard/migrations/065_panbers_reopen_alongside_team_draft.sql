-- Keep the one normal shared draft per school, but allow historical submitted
-- assessments to be reopened while that normal draft remains untouched.
DROP INDEX IF EXISTS idx_portal_team_one_draft;
CREATE UNIQUE INDEX IF NOT EXISTS idx_portal_team_one_draft
    ON portal_assessments (school_id)
    WHERE assessment_mode = 'team' AND status = 'draft' AND period_locked = FALSE;
