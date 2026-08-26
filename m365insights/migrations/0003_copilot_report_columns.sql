-- Align the Copilot usage table with the columns the Graph API actually
-- returns (copilotReportRoot: getMicrosoft365CopilotUsageUserDetail).
--
-- v1 adds a Copilot Chat activity date the original schema omitted.
-- v2 adds prompt counts and agent activity, which serve the Agent Usage
-- module planned in ADR-0001.

ALTER TABLE copilot_user_activity ADD COLUMN copilot_chat_last_activity_date VARCHAR(10) NULL;
ALTER TABLE copilot_user_activity ADD COLUMN report_period VARCHAR(8) NULL;
ALTER TABLE copilot_user_activity ADD COLUMN report_refresh_date VARCHAR(10) NULL;

-- v2 fields. Null when the collector requests v1.
ALTER TABLE copilot_user_activity ADD COLUMN prompts_all_apps INTEGER NULL;
ALTER TABLE copilot_user_activity ADD COLUMN prompts_chat_work INTEGER NULL;
ALTER TABLE copilot_user_activity ADD COLUMN prompts_chat_web INTEGER NULL;
ALTER TABLE copilot_user_activity ADD COLUMN active_usage_days INTEGER NULL;
ALTER TABLE copilot_user_activity ADD COLUMN chat_work_last_activity_date VARCHAR(10) NULL;
ALTER TABLE copilot_user_activity ADD COLUMN chat_web_last_activity_date VARCHAR(10) NULL;
ALTER TABLE copilot_user_activity ADD COLUMN m365_copilot_last_activity_date VARCHAR(10) NULL;
ALTER TABLE copilot_user_activity ADD COLUMN edge_last_activity_date VARCHAR(10) NULL;
ALTER TABLE copilot_user_activity ADD COLUMN agent_last_activity_date VARCHAR(10) NULL;
