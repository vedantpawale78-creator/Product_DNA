-- Migration 002: ProductDNA Complete Lifecycle, Roles, Verification & Public QR Passport
-- Safe incremental migration preserving all existing Part 1 tables and rows.
-- Run supabase/schema.sql (idempotent) or this migration in Supabase SQL Editor.

-- 1. Extend existing Part 1 tables safely
ALTER TABLE device ADD COLUMN IF NOT EXISTS owner_id            UUID REFERENCES auth.users(id) ON DELETE SET NULL;
ALTER TABLE device ADD COLUMN IF NOT EXISTS manufacturer_name   TEXT;
ALTER TABLE device ADD COLUMN IF NOT EXISTS model_name          TEXT;
ALTER TABLE device ADD COLUMN IF NOT EXISTS serial_number       TEXT;
ALTER TABLE device ADD COLUMN IF NOT EXISTS verification_status TEXT NOT NULL DEFAULT 'verified';
ALTER TABLE device ADD COLUMN IF NOT EXISTS lifecycle_stage     TEXT NOT NULL DEFAULT 'active';
ALTER TABLE device ADD COLUMN IF NOT EXISTS last_scan_at        TIMESTAMPTZ;
ALTER TABLE device ADD COLUMN IF NOT EXISTS updated_at          TIMESTAMPTZ NOT NULL DEFAULT NOW();

ALTER TABLE scans ADD COLUMN IF NOT EXISTS scan_type    TEXT NOT NULL DEFAULT 'verification';
ALTER TABLE scans ADD COLUMN IF NOT EXISTS triggered_by UUID REFERENCES auth.users(id) ON DELETE SET NULL;

ALTER TABLE trust_scores ADD COLUMN IF NOT EXISTS scan_id      UUID REFERENCES scans(id) ON DELETE SET NULL;
ALTER TABLE trust_scores ADD COLUMN IF NOT EXISTS health_score INTEGER CHECK (health_score BETWEEN 0 AND 100);

ALTER TABLE tamper_events ADD COLUMN IF NOT EXISTS scan_id UUID REFERENCES scans(id) ON DELETE SET NULL;

-- Note: For full user_profiles, lifecycle_events, get_public_passport(), and RLS policies,
-- execute ../schema.sql which is completely idempotent and preserves existing data.
