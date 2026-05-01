-- web/db/migrations/002_electorate_ai_columns.sql
-- Run as: sudo -n -u postgres psql -d hansard -f this_file.sql
-- Tables owned by postgres; day-to-day DML uses hansard_svc

ALTER TABLE speakers ADD COLUMN IF NOT EXISTS electorate TEXT;
ALTER TABLE speeches  ADD COLUMN IF NOT EXISTS summary TEXT;
ALTER TABLE speeches  ADD COLUMN IF NOT EXISTS representative_quote TEXT;
