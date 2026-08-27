-- Copilot Chat reporting.
--
-- The daily aggregate gained chat columns so the Chat report and the app
-- breakdown can be served from the same derived table as every other report,
-- rather than each querying the user-detail table directly (ADR-0005).
--
-- Prompt totals are null under COPILOT_REPORT_VERSION=v1: the v1 report shape
-- carries activity dates but no prompt counts. They populate once the collector
-- requests v2.

ALTER TABLE copilot_adoption_daily ADD COLUMN chat_active INTEGER NOT NULL DEFAULT 0;
ALTER TABLE copilot_adoption_daily ADD COLUMN chat_work_active INTEGER NOT NULL DEFAULT 0;
ALTER TABLE copilot_adoption_daily ADD COLUMN chat_web_active INTEGER NOT NULL DEFAULT 0;
ALTER TABLE copilot_adoption_daily ADD COLUMN prompts_chat_work_total INTEGER NULL;
ALTER TABLE copilot_adoption_daily ADD COLUMN prompts_chat_web_total INTEGER NULL;
ALTER TABLE copilot_adoption_daily ADD COLUMN prompts_all_apps_total INTEGER NULL;
