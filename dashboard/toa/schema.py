TOA_ARCHIVE_SQL = """
CREATE TABLE IF NOT EXISTS dashboard_toa_results (
    public_id UUID PRIMARY KEY,
    school_npsn TEXT NOT NULL,
    student_name TEXT NOT NULL,
    student_identifier TEXT,
    assessment_title TEXT NOT NULL,
    status TEXT NOT NULL,
    score NUMERIC,
    max_score NUMERIC,
    submitted_at TIMESTAMP,
    detail_compressed BYTEA NOT NULL,
    imported_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_toa_results_school
    ON dashboard_toa_results (school_npsn, assessment_title, student_name);
"""
