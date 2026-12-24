-- Ledger rows and audit events are facts: corrections are new rows, never edits.
-- These triggers reject UPDATE and DELETE outright, so even a raw psql session
-- or a future bug cannot rewrite history.
CREATE OR REPLACE FUNCTION ysws_append_only() RETURNS trigger AS $$
BEGIN
  RAISE EXCEPTION '% is append-only: % is not allowed', TG_TABLE_NAME, TG_OP;
END;
$$ LANGUAGE plpgsql;
--> statement-breakpoint
CREATE TRIGGER ledger_entries_append_only BEFORE UPDATE OR DELETE ON ledger_entries
  FOR EACH ROW EXECUTE FUNCTION ysws_append_only();
--> statement-breakpoint
CREATE TRIGGER audit_events_append_only BEFORE UPDATE OR DELETE ON audit_events
  FOR EACH ROW EXECUTE FUNCTION ysws_append_only();
