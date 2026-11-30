-- NULL preserves "not yet declared" for historical reports. Schools must fill
-- both counts explicitly before saving totals or submitting a draft report.
ALTER TABLE monev_bos_reports
    ADD COLUMN IF NOT EXISTS bosp_activity_count INTEGER CHECK (bosp_activity_count >= 0),
    ADD COLUMN IF NOT EXISTS bop_activity_count INTEGER CHECK (bop_activity_count >= 0);
