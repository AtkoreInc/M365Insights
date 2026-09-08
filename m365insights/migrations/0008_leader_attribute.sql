-- The executiveLeader attribute, collected for validation only.
--
-- Additive: one nullable column. The hierarchy comes from group membership;
-- this value is never used to build it. It is collected so the Data Quality
-- report can tell which people have no leader recorded in Active Directory, or
-- a value naming somebody who no longer has an account - the records that need
-- correcting at source.

ALTER TABLE org_group_member ADD COLUMN leader_attribute VARCHAR(256) NULL;
