-- Migration 003: Manufacturer-First Digital Product Passport Upgrade
-- Safe incremental migration preserving all existing tables and rows.
-- Run supabase/schema.sql (idempotent) or apply these column/table additions first.

ALTER TABLE user_profiles ADD COLUMN IF NOT EXISTS requested_role TEXT;
ALTER TABLE user_profiles ADD COLUMN IF NOT EXISTS role_status    TEXT NOT NULL DEFAULT 'approved';

ALTER TABLE device ADD COLUMN IF NOT EXISTS manufacturer_id        UUID REFERENCES auth.users(id) ON DELETE SET NULL;
ALTER TABLE device ADD COLUMN IF NOT EXISTS brand                  TEXT;
ALTER TABLE device ADD COLUMN IF NOT EXISTS manufacturing_date     DATE;
ALTER TABLE device ADD COLUMN IF NOT EXISTS manufacturing_location TEXT;
ALTER TABLE device ADD COLUMN IF NOT EXISTS warranty_months        INTEGER DEFAULT 12;
ALTER TABLE device ADD COLUMN IF NOT EXISTS warranty_expiry        DATE;
ALTER TABLE device ADD COLUMN IF NOT EXISTS warranty_terms         TEXT;
ALTER TABLE device ADD COLUMN IF NOT EXISTS original_hardware      JSONB NOT NULL DEFAULT '{}';

-- Copy existing baseline_snapshot into original_hardware for pre-existing rows
UPDATE device
SET original_hardware = baseline_snapshot
WHERE (original_hardware IS NULL OR original_hardware = '{}'::JSONB)
  AND baseline_snapshot IS NOT NULL
  AND baseline_snapshot <> '{}'::JSONB;

-- For full RPCs (register_manufacturer_device, claim_device, initiate_ownership_transfer,
-- accept_ownership_transfer, approve_user_role, lookup_device_public, get_public_passport)
-- and updated RLS policies, execute ../schema.sql which is fully idempotent.
