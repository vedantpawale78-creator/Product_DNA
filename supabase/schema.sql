-- ProductDNA – Intelligent Digital Product Passport
-- Complete Manufacturer-First Supabase / PostgreSQL Schema (Idempotent)
-- Run this in the Supabase SQL Editor.

-- ============================================================
-- EXTENSIONS
-- ============================================================
CREATE EXTENSION IF NOT EXISTS "pgcrypto";

-- ============================================================
-- 1. UNIFIED USER PROFILES & ROLE-BASED ACCESS CONTROL
-- ============================================================
CREATE TABLE IF NOT EXISTS user_profiles (
    id             UUID        PRIMARY KEY REFERENCES auth.users(id) ON DELETE CASCADE,
    email          TEXT        NOT NULL,
    full_name      TEXT,
    role           TEXT        NOT NULL DEFAULT 'buyer'
                               CHECK (role IN (
                                   'manufacturer',
                                   'owner',
                                   'service_center',
                                   'refurbisher',
                                   'buyer',
                                   'recycler'
                               )),
    requested_role TEXT        CHECK (requested_role IN (
                                   'manufacturer',
                                   'owner',
                                   'service_center',
                                   'refurbisher',
                                   'buyer',
                                   'recycler'
                               )),
    role_status    TEXT        NOT NULL DEFAULT 'approved'
                               CHECK (role_status IN ('approved', 'pending', 'rejected')),
    organization   TEXT,
    user_code      TEXT,
    phone          TEXT,
    locality       TEXT,
    created_at     TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

ALTER TABLE user_profiles ADD COLUMN IF NOT EXISTS requested_role TEXT;
ALTER TABLE user_profiles ADD COLUMN IF NOT EXISTS role_status    TEXT NOT NULL DEFAULT 'approved';
ALTER TABLE user_profiles ADD COLUMN IF NOT EXISTS user_code      TEXT;
ALTER TABLE user_profiles ADD COLUMN IF NOT EXISTS phone          TEXT;
ALTER TABLE user_profiles ADD COLUMN IF NOT EXISTS locality       TEXT;

CREATE UNIQUE INDEX IF NOT EXISTS idx_user_profiles_user_code
    ON public.user_profiles (user_code)
    WHERE user_code IS NOT NULL AND user_code <> '';

UPDATE public.user_profiles SET role = 'manufacturer' WHERE role = 'admin';
ALTER TABLE public.user_profiles DROP CONSTRAINT IF EXISTS user_profiles_role_check;
ALTER TABLE public.user_profiles ADD CONSTRAINT user_profiles_role_check
    CHECK (role IN ('manufacturer', 'owner', 'service_center', 'refurbisher', 'buyer', 'recycler'));

-- Remove deprecated admin RPCs if present from earlier runs
DROP FUNCTION IF EXISTS public.approve_user_role(UUID, TEXT, BOOLEAN);
DROP FUNCTION IF EXISTS public.has_admin_user();
DROP FUNCTION IF EXISTS public.claim_initial_admin();

CREATE OR REPLACE FUNCTION public.current_user_role()
RETURNS TEXT
LANGUAGE sql
STABLE
SECURITY DEFINER
SET search_path = public
AS $$
    SELECT role FROM public.user_profiles WHERE id = auth.uid() LIMIT 1;
$$;

-- Unified signup trigger: activates owner / backend-provisioned roles and populates generated user_code
CREATE OR REPLACE FUNCTION public.handle_new_user()
RETURNS TRIGGER
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
DECLARE
    want_role TEXT;
    gen_code  TEXT;
BEGIN
    want_role := COALESCE(NEW.raw_user_meta_data->>'role', 'owner');

    IF want_role NOT IN ('manufacturer', 'owner', 'service_center', 'refurbisher', 'buyer', 'recycler') THEN
        want_role := 'owner';
    END IF;

    gen_code := COALESCE(
        NULLIF(NEW.raw_user_meta_data->>'user_code', ''),
        'USR-' || UPPER(SUBSTRING(REPLACE(NEW.id::TEXT, '-', ''), 1, 8))
    );

    INSERT INTO public.user_profiles (id, email, full_name, role, requested_role, role_status, organization, user_code, phone, locality)
    VALUES (
        NEW.id,
        COALESCE(NEW.email, ''),
        NULLIF(NEW.raw_user_meta_data->>'full_name', ''),
        want_role,
        NULL,
        'approved',
        NULLIF(NEW.raw_user_meta_data->>'organization', ''),
        gen_code,
        NULLIF(NEW.raw_user_meta_data->>'phone', ''),
        NULLIF(NEW.raw_user_meta_data->>'locality', '')
    )
    ON CONFLICT (id) DO UPDATE SET
        full_name = COALESCE(EXCLUDED.full_name, public.user_profiles.full_name),
        user_code = COALESCE(public.user_profiles.user_code, EXCLUDED.user_code),
        phone     = COALESCE(EXCLUDED.phone, public.user_profiles.phone),
        locality  = COALESCE(EXCLUDED.locality, public.user_profiles.locality);

    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS on_auth_user_created ON auth.users;
CREATE TRIGGER on_auth_user_created
    AFTER INSERT ON auth.users
    FOR EACH ROW EXECUTE FUNCTION public.handle_new_user();

-- Backfill profiles for any auth.users created before schema.sql was run
INSERT INTO public.user_profiles (id, email, full_name, role, role_status, organization)
SELECT
    u.id,
    COALESCE(u.email, ''),
    NULLIF(u.raw_user_meta_data->>'full_name', ''),
    'buyer',
    'approved',
    NULLIF(u.raw_user_meta_data->>'organization', '')
FROM auth.users u
ON CONFLICT (id) DO NOTHING;

-- ============================================================
-- 2. DEVICE & MANUFACTURING RECORDS
-- ============================================================
CREATE TABLE IF NOT EXISTS device (
    id                  UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
    device_id           TEXT        NOT NULL UNIQUE,
    nickname            TEXT        NOT NULL DEFAULT 'My Laptop',
    baseline_snapshot   JSONB       NOT NULL DEFAULT '{}',
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

ALTER TABLE device ADD COLUMN IF NOT EXISTS owner_id               UUID REFERENCES auth.users(id) ON DELETE SET NULL;
ALTER TABLE device ADD COLUMN IF NOT EXISTS manufacturer_id        UUID REFERENCES auth.users(id) ON DELETE SET NULL;
ALTER TABLE device ADD COLUMN IF NOT EXISTS manufacturer_name      TEXT;
ALTER TABLE device ADD COLUMN IF NOT EXISTS brand                  TEXT;
ALTER TABLE device ADD COLUMN IF NOT EXISTS model_name             TEXT;
ALTER TABLE device ADD COLUMN IF NOT EXISTS serial_number          TEXT;
ALTER TABLE device ADD COLUMN IF NOT EXISTS manufacturing_date     DATE;
ALTER TABLE device ADD COLUMN IF NOT EXISTS manufacturing_location TEXT;
ALTER TABLE device ADD COLUMN IF NOT EXISTS warranty_months        INTEGER DEFAULT 12;
ALTER TABLE device ADD COLUMN IF NOT EXISTS warranty_expiry        DATE;
ALTER TABLE device ADD COLUMN IF NOT EXISTS warranty_terms         TEXT;
ALTER TABLE device ADD COLUMN IF NOT EXISTS original_hardware      JSONB NOT NULL DEFAULT '{}';
ALTER TABLE device ADD COLUMN IF NOT EXISTS verification_status    TEXT NOT NULL DEFAULT 'verified';
ALTER TABLE device ADD COLUMN IF NOT EXISTS lifecycle_stage        TEXT NOT NULL DEFAULT 'manufactured';
ALTER TABLE device ADD COLUMN IF NOT EXISTS last_scan_at           TIMESTAMPTZ;
ALTER TABLE device ADD COLUMN IF NOT EXISTS updated_at             TIMESTAMPTZ NOT NULL DEFAULT NOW();

-- Backfill existing Part 1 devices safely
UPDATE device
SET original_hardware = baseline_snapshot
WHERE (original_hardware IS NULL OR original_hardware = '{}'::JSONB)
  AND baseline_snapshot IS NOT NULL
  AND baseline_snapshot <> '{}'::JSONB;

UPDATE device
SET serial_number = NULLIF(baseline_snapshot->'motherboard'->>'serial', 'Unknown'),
    manufacturer_name = COALESCE(manufacturer_name, baseline_snapshot->'motherboard'->>'system_manufacturer', baseline_snapshot->'motherboard'->>'manufacturer'),
    model_name = COALESCE(model_name, baseline_snapshot->'motherboard'->>'system_model', baseline_snapshot->'motherboard'->>'product')
WHERE serial_number IS NULL AND baseline_snapshot ? 'motherboard';

CREATE INDEX IF NOT EXISTS idx_device_device_id     ON device (device_id);
CREATE INDEX IF NOT EXISTS idx_device_owner_id      ON device (owner_id);
CREATE UNIQUE INDEX IF NOT EXISTS idx_device_serial_unique
    ON device (LOWER(serial_number))
    WHERE serial_number IS NOT NULL AND serial_number <> '';

-- Private table for hashed claim codes (never exposed to client SELECTs)
CREATE TABLE IF NOT EXISTS device_claim_secrets (
    device_id       TEXT        PRIMARY KEY REFERENCES device(device_id) ON DELETE CASCADE,
    claim_code_hash TEXT        NOT NULL,
    created_by      UUID        REFERENCES auth.users(id) ON DELETE SET NULL,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- ============================================================
-- 3. CLAIMS, TRANSFERS & REGISTRATION REQUESTS
-- ============================================================
CREATE TABLE IF NOT EXISTS device_claims (
    id                  UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
    device_id           TEXT        NOT NULL REFERENCES device(device_id) ON DELETE CASCADE,
    claimed_by          UUID        NOT NULL REFERENCES auth.users(id) ON DELETE CASCADE,
    verification_method TEXT        NOT NULL DEFAULT 'claim_code',
    status              TEXT        NOT NULL DEFAULT 'approved'
                                    CHECK (status IN ('pending', 'approved', 'rejected')),
    claimed_at          TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_device_claims_device ON device_claims (device_id);

CREATE TABLE IF NOT EXISTS ownership_transfers (
    id                 UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
    device_id          TEXT        NOT NULL REFERENCES device(device_id) ON DELETE CASCADE,
    from_owner_id      UUID        NOT NULL REFERENCES auth.users(id),
    to_owner_email     TEXT,
    to_owner_id        UUID        REFERENCES auth.users(id),
    transfer_code_hash TEXT,
    status             TEXT        NOT NULL DEFAULT 'pending'
                                   CHECK (status IN ('pending', 'accepted', 'cancelled')),
    notes              TEXT,
    created_at         TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    completed_at       TIMESTAMPTZ
);

CREATE INDEX IF NOT EXISTS idx_transfers_device ON ownership_transfers (device_id);
ALTER TABLE ownership_transfers ALTER COLUMN transfer_code_hash DROP NOT NULL;

CREATE TABLE IF NOT EXISTS registration_requests (
    id              UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
    serial_number   TEXT        NOT NULL,
    brand           TEXT,
    model_name      TEXT,
    requester_id    UUID        REFERENCES auth.users(id) ON DELETE SET NULL,
    requester_email TEXT,
    notes           TEXT,
    status          TEXT        NOT NULL DEFAULT 'open'
                                CHECK (status IN ('open', 'reviewed', 'registered', 'rejected')),
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- ============================================================
-- 4. SCANS, TRUST SCORES, TAMPER EVENTS & LIFECYCLE EVENTS
-- ============================================================
CREATE TABLE IF NOT EXISTS scans (
    id           UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
    device_id    TEXT        NOT NULL REFERENCES device(device_id) ON DELETE CASCADE,
    snapshot     JSONB       NOT NULL DEFAULT '{}',
    flags        JSONB       NOT NULL DEFAULT '[]',
    scan_type    TEXT        NOT NULL DEFAULT 'verification',
    triggered_by UUID        REFERENCES auth.users(id) ON DELETE SET NULL,
    created_at   TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

ALTER TABLE scans ADD COLUMN IF NOT EXISTS scan_type    TEXT NOT NULL DEFAULT 'verification';
ALTER TABLE scans ADD COLUMN IF NOT EXISTS triggered_by UUID REFERENCES auth.users(id) ON DELETE SET NULL;

CREATE INDEX IF NOT EXISTS idx_scans_device_id  ON scans (device_id);
CREATE INDEX IF NOT EXISTS idx_scans_created_at ON scans (created_at DESC);

CREATE TABLE IF NOT EXISTS trust_scores (
    id           UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
    device_id    TEXT        NOT NULL REFERENCES device(device_id) ON DELETE CASCADE,
    score        INTEGER     NOT NULL CHECK (score BETWEEN 0 AND 100),
    breakdown    JSONB       NOT NULL DEFAULT '[]',
    rul_months   INTEGER,
    analysis     JSONB       NOT NULL DEFAULT '{}',
    scan_id      UUID        REFERENCES scans(id) ON DELETE SET NULL,
    health_score INTEGER     CHECK (health_score BETWEEN 0 AND 100),
    created_at   TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

ALTER TABLE trust_scores ADD COLUMN IF NOT EXISTS scan_id      UUID REFERENCES scans(id) ON DELETE SET NULL;
ALTER TABLE trust_scores ADD COLUMN IF NOT EXISTS health_score INTEGER CHECK (health_score BETWEEN 0 AND 100);
ALTER TABLE trust_scores ADD COLUMN IF NOT EXISTS analysis     JSONB NOT NULL DEFAULT '{}';

CREATE INDEX IF NOT EXISTS idx_trust_scores_device_id  ON trust_scores (device_id);
CREATE INDEX IF NOT EXISTS idx_trust_scores_created_at ON trust_scores (created_at DESC);

CREATE TABLE IF NOT EXISTS tamper_events (
    id          UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
    device_id   TEXT        NOT NULL REFERENCES device(device_id) ON DELETE CASCADE,
    event_type  TEXT        NOT NULL,
    detected_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    source      TEXT        NOT NULL,
    status      TEXT        NOT NULL DEFAULT 'unverified',
    metadata    JSONB       NOT NULL DEFAULT '{}',
    scan_id     UUID        REFERENCES scans(id) ON DELETE SET NULL,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

ALTER TABLE tamper_events ADD COLUMN IF NOT EXISTS scan_id UUID REFERENCES scans(id) ON DELETE SET NULL;

CREATE INDEX IF NOT EXISTS idx_tamper_events_device_id   ON tamper_events (device_id);
CREATE INDEX IF NOT EXISTS idx_tamper_events_detected_at ON tamper_events (detected_at DESC);

CREATE TABLE IF NOT EXISTS lifecycle_events (
    id                  UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
    device_id           TEXT        NOT NULL REFERENCES device(device_id) ON DELETE CASCADE,
    event_type          TEXT        NOT NULL,
    title               TEXT        NOT NULL,
    description         TEXT        NOT NULL DEFAULT '',
    component           TEXT,
    previous_value      TEXT,
    new_value           TEXT,
    performed_by        UUID        REFERENCES auth.users(id) ON DELETE SET NULL,
    actor_email         TEXT,
    actor_name          TEXT,
    actor_role          TEXT,
    organization        TEXT,
    verification_status TEXT        NOT NULL DEFAULT 'not_applicable'
                                    CHECK (verification_status IN (
                                        'not_applicable',
                                        'verification_pending',
                                        'verified',
                                        'rejected'
                                    )),
    verification_notes  TEXT,
    verified_scan_id    UUID        REFERENCES scans(id) ON DELETE SET NULL,
    verified_at         TIMESTAMPTZ,
    metadata            JSONB       NOT NULL DEFAULT '{}',
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

ALTER TABLE lifecycle_events ADD COLUMN IF NOT EXISTS actor_name             TEXT;
ALTER TABLE lifecycle_events ADD COLUMN IF NOT EXISTS service_center_address TEXT;
ALTER TABLE lifecycle_events ADD COLUMN IF NOT EXISTS part_changed           BOOLEAN NOT NULL DEFAULT FALSE;
ALTER TABLE lifecycle_events DROP CONSTRAINT IF EXISTS lifecycle_events_event_type_check;
ALTER TABLE lifecycle_events ADD CONSTRAINT lifecycle_events_event_type_check
    CHECK (event_type IN (
        'registration',
        'first_ownership_claim',
        'hardware_upgrade',
        'repair',
        'component_replacement',
        'ownership_transfer',
        'refurbishment',
        'recycling',
        'rebaseline'
    ));

CREATE INDEX IF NOT EXISTS idx_lifecycle_device_id  ON lifecycle_events (device_id);
CREATE INDEX IF NOT EXISTS idx_lifecycle_created_at ON lifecycle_events (created_at DESC);

-- ============================================================
-- 5. SECURITY-DEFINER WORKFLOW RPCs
-- ============================================================

-- A. Manufacturer Registration RPC
DROP FUNCTION IF EXISTS public.register_manufacturer_device(TEXT, TEXT, TEXT, TEXT, TEXT, TEXT, DATE, TEXT, INTEGER, TEXT, JSONB, TEXT);
CREATE OR REPLACE FUNCTION public.register_manufacturer_device(
    p_device_id              TEXT,
    p_nickname               TEXT,
    p_manufacturer_name      TEXT,
    p_brand                  TEXT,
    p_model_name             TEXT,
    p_serial_number          TEXT,
    p_manufacturing_date     DATE,
    p_manufacturing_location TEXT,
    p_warranty_months        INTEGER,
    p_warranty_terms         TEXT,
    p_original_hardware      JSONB,
    p_claim_code             TEXT DEFAULT ''
)
RETURNS JSONB
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public, extensions
AS $$
DECLARE
    v_role        TEXT;
    v_email       TEXT;
    v_org         TEXT;
    v_expiry      DATE;
    v_hash        TEXT;
BEGIN
    SELECT role, email, organization INTO v_role, v_email, v_org
    FROM public.user_profiles WHERE id = auth.uid();

    IF v_role <> 'manufacturer' THEN
        RAISE EXCEPTION 'Only manufacturers can register factory devices.';
    END IF;

    IF COALESCE(TRIM(p_serial_number), '') = '' OR COALESCE(TRIM(p_device_id), '') = '' THEN
        RAISE EXCEPTION 'Device ID and Serial Number are required.';
    END IF;

    v_expiry := CASE
        WHEN p_manufacturing_date IS NOT NULL AND p_warranty_months IS NOT NULL
        THEN (p_manufacturing_date + (p_warranty_months || ' months')::INTERVAL)::DATE
        ELSE NULL
    END;

    v_hash := CASE
        WHEN COALESCE(TRIM(p_claim_code), '') <> ''
        THEN encode(digest(TRIM(p_claim_code), 'sha256'), 'hex')
        ELSE NULL
    END;

    INSERT INTO public.device (
        device_id,
        nickname,
        baseline_snapshot,
        original_hardware,
        manufacturer_id,
        manufacturer_name,
        brand,
        model_name,
        serial_number,
        manufacturing_date,
        manufacturing_location,
        warranty_months,
        warranty_expiry,
        warranty_terms,
        verification_status,
        lifecycle_stage
    ) VALUES (
        TRIM(p_device_id),
        COALESCE(NULLIF(TRIM(p_nickname), ''), TRIM(p_brand) || ' ' || TRIM(p_model_name)),
        COALESCE(p_original_hardware, '{}'::JSONB),
        COALESCE(p_original_hardware, '{}'::JSONB),
        auth.uid(),
        TRIM(p_manufacturer_name),
        TRIM(p_brand),
        TRIM(p_model_name),
        TRIM(p_serial_number),
        p_manufacturing_date,
        NULLIF(TRIM(p_manufacturing_location), ''),
        COALESCE(p_warranty_months, 12),
        v_expiry,
        NULLIF(TRIM(p_warranty_terms), ''),
        'verified',
        'manufactured'
    );

    IF v_hash IS NOT NULL THEN
        INSERT INTO public.device_claim_secrets (device_id, claim_code_hash, created_by)
        VALUES (TRIM(p_device_id), v_hash, auth.uid())
        ON CONFLICT (device_id) DO UPDATE SET claim_code_hash = EXCLUDED.claim_code_hash;
    END IF;

    INSERT INTO public.lifecycle_events (
        device_id,
        event_type,
        title,
        description,
        performed_by,
        actor_email,
        actor_role,
        organization,
        verification_status,
        metadata
    ) VALUES (
        TRIM(p_device_id),
        'registration',
        'Manufactured & Registered',
        'Original factory passport and hardware baseline created by manufacturer.',
        auth.uid(),
        v_email,
        v_role,
        COALESCE(v_org, TRIM(p_manufacturer_name)),
        'verified',
        jsonb_build_object(
            'brand', p_brand,
            'model', p_model_name,
            'manufacturing_location', p_manufacturing_location
        )
    );

    -- Close any open registration requests for this serial
    UPDATE public.registration_requests
    SET status = 'registered'
    WHERE LOWER(serial_number) = LOWER(TRIM(p_serial_number)) AND status = 'open';

    RETURN jsonb_build_object(
        'ok', TRUE,
        'device_id', TRIM(p_device_id),
        'serial_number', TRIM(p_serial_number)
    );
END;
$$;

GRANT EXECUTE ON FUNCTION public.register_manufacturer_device(TEXT, TEXT, TEXT, TEXT, TEXT, TEXT, DATE, TEXT, INTEGER, TEXT, JSONB, TEXT) TO authenticated;

-- B. Buyer Device Claiming RPC (Single active owner, duplicate claim prevention)
DROP FUNCTION IF EXISTS public.claim_device(TEXT, TEXT);
CREATE OR REPLACE FUNCTION public.claim_device(
    p_device_id  TEXT,
    p_claim_code TEXT DEFAULT ''
)
RETURNS JSONB
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public, extensions
AS $$
DECLARE
    v_dev         RECORD;
    v_user_role   TEXT;
    v_user_email  TEXT;
    v_user_name   TEXT;
BEGIN
    IF auth.uid() IS NULL THEN
        RAISE EXCEPTION 'Please sign in before claiming a device.';
    END IF;

    SELECT * INTO v_dev FROM public.device WHERE device_id = TRIM(p_device_id) LIMIT 1;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'Device not found in ProductDNA registry.';
    END IF;

    IF v_dev.owner_id IS NOT NULL THEN
        IF v_dev.owner_id = auth.uid() THEN
            RAISE EXCEPTION 'You already own this device.';
        ELSE
            RAISE EXCEPTION 'This device has already been claimed by another owner.';
        END IF;
    END IF;

    SELECT role, email, full_name INTO v_user_role, v_user_email, v_user_name
    FROM public.user_profiles WHERE id = auth.uid();

    UPDATE public.device
    SET owner_id = auth.uid(),
        lifecycle_stage = CASE WHEN lifecycle_stage = 'manufactured' THEN 'active' ELSE lifecycle_stage END,
        updated_at = NOW()
    WHERE device_id = v_dev.device_id AND owner_id IS NULL;

    -- Upgrade buyer -> owner automatically upon valid claim
    IF v_user_role = 'buyer' THEN
        UPDATE public.user_profiles SET role = 'owner' WHERE id = auth.uid();
        v_user_role := 'owner';
    END IF;

    INSERT INTO public.device_claims (device_id, claimed_by, verification_method, status)
    VALUES (v_dev.device_id, auth.uid(), 'account_claim', 'approved');

    INSERT INTO public.lifecycle_events (
        device_id,
        event_type,
        title,
        description,
        performed_by,
        actor_email,
        actor_name,
        actor_role,
        verification_status
    ) VALUES (
        v_dev.device_id,
        'first_ownership_claim',
        'First Ownership Claimed',
        'Device ownership claimed and linked to owner account.',
        auth.uid(),
        v_user_email,
        v_user_name,
        v_user_role,
        'verified'
    );

    RETURN jsonb_build_object('ok', TRUE, 'device_id', v_dev.device_id, 'owner_id', auth.uid());
END;
$$;

GRANT EXECUTE ON FUNCTION public.claim_device(TEXT, TEXT) TO authenticated;

-- C. Ownership Transfer RPCs
DROP FUNCTION IF EXISTS public.initiate_ownership_transfer(TEXT, TEXT, TEXT, TEXT);
DROP FUNCTION IF EXISTS public.initiate_ownership_transfer(TEXT, TEXT, TEXT);
CREATE OR REPLACE FUNCTION public.initiate_ownership_transfer(
    p_device_id TEXT,
    p_to_email  TEXT DEFAULT '',
    p_notes     TEXT DEFAULT ''
)
RETURNS JSONB
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
DECLARE
    v_dev RECORD;
BEGIN
    IF auth.uid() IS NULL THEN
        RAISE EXCEPTION 'Authentication required.';
    END IF;

    SELECT * INTO v_dev FROM public.device WHERE device_id = TRIM(p_device_id) LIMIT 1;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'Device not found.';
    END IF;

    IF v_dev.owner_id IS DISTINCT FROM auth.uid() THEN
        RAISE EXCEPTION 'Only the current verified owner can initiate an ownership transfer.';
    END IF;

    UPDATE public.ownership_transfers
    SET status = 'cancelled'
    WHERE device_id = v_dev.device_id AND status = 'pending';

    INSERT INTO public.ownership_transfers (
        device_id,
        from_owner_id,
        to_owner_email,
        transfer_code_hash,
        status,
        notes
    ) VALUES (
        v_dev.device_id,
        v_dev.owner_id,
        NULLIF(LOWER(TRIM(COALESCE(p_to_email, ''))), ''),
        NULL,
        'pending',
        NULLIF(TRIM(COALESCE(p_notes, '')), '')
    );

    RETURN jsonb_build_object('ok', TRUE, 'device_id', v_dev.device_id, 'status', 'pending');
END;
$$;

GRANT EXECUTE ON FUNCTION public.initiate_ownership_transfer(TEXT, TEXT, TEXT) TO authenticated;

DROP FUNCTION IF EXISTS public.accept_ownership_transfer(TEXT, TEXT);
DROP FUNCTION IF EXISTS public.accept_ownership_transfer(TEXT);
CREATE OR REPLACE FUNCTION public.accept_ownership_transfer(
    p_device_id TEXT
)
RETURNS JSONB
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
DECLARE
    v_tr         RECORD;
    v_user_email TEXT;
    v_user_name  TEXT;
    v_user_role  TEXT;
BEGIN
    IF auth.uid() IS NULL THEN
        RAISE EXCEPTION 'Please sign in to accept ownership transfer.';
    END IF;

    SELECT role, email, full_name INTO v_user_role, v_user_email, v_user_name
    FROM public.user_profiles WHERE id = auth.uid();

    SELECT * INTO v_tr
    FROM public.ownership_transfers
    WHERE device_id = TRIM(p_device_id) AND status = 'pending'
    ORDER BY created_at DESC
    LIMIT 1;

    IF NOT FOUND THEN
        RAISE EXCEPTION 'No pending ownership transfer found for this device.';
    END IF;

    IF v_tr.from_owner_id = auth.uid() THEN
        RAISE EXCEPTION 'Current owner cannot accept their own transfer.';
    END IF;

    IF v_tr.to_owner_email IS NOT NULL AND LOWER(v_user_email) <> v_tr.to_owner_email THEN
        RAISE EXCEPTION 'This ownership transfer is designated for another email address.';
    END IF;

    UPDATE public.device
    SET owner_id = auth.uid(),
        lifecycle_stage = 'active',
        updated_at = NOW()
    WHERE device_id = TRIM(p_device_id);

    IF v_user_role = 'buyer' THEN
        UPDATE public.user_profiles SET role = 'owner' WHERE id = auth.uid();
        v_user_role := 'owner';
    END IF;

    UPDATE public.ownership_transfers
    SET status = 'accepted',
        to_owner_id = auth.uid(),
        completed_at = NOW()
    WHERE id = v_tr.id;

    INSERT INTO public.lifecycle_events (
        device_id,
        event_type,
        title,
        description,
        performed_by,
        actor_email,
        actor_name,
        actor_role,
        verification_status,
        metadata
    ) VALUES (
        TRIM(p_device_id),
        'ownership_transfer',
        'Ownership Transferred',
        COALESCE(v_tr.notes, 'Verified peer-to-peer ownership transfer completed.'),
        auth.uid(),
        v_user_email,
        v_user_name,
        v_user_role,
        'verified',
        jsonb_build_object('transfer_id', v_tr.id)
    );

    RETURN jsonb_build_object('ok', TRUE, 'device_id', TRIM(p_device_id), 'new_owner_id', auth.uid());
END;
$$;

GRANT EXECUTE ON FUNCTION public.accept_ownership_transfer(TEXT) TO authenticated;

-- D. Sanitized Hardware Helper & Public Read-Only QR Passport RPC
CREATE OR REPLACE FUNCTION public._sanitize_hw_snapshot(snap JSONB)
RETURNS JSONB
LANGUAGE sql
IMMUTABLE
AS $$
    SELECT jsonb_build_object(
        'os', jsonb_build_object(
            'name', snap->'os'->'name',
            'edition', snap->'os'->'edition',
            'architecture', snap->'os'->'architecture',
            'build', snap->'os'->'build'
        ),
        'cpu', jsonb_build_object(
            'model', snap->'cpu'->'model',
            'manufacturer', snap->'cpu'->'manufacturer',
            'physical_cores', snap->'cpu'->'physical_cores',
            'logical_cores', snap->'cpu'->'logical_cores',
            'max_freq_mhz', snap->'cpu'->'max_freq_mhz'
        ),
        'ram', COALESCE((
            SELECT jsonb_agg(jsonb_build_object(
                'summary', jsonb_build_object(
                    'installed_gb', elem->'summary'->'installed_gb',
                    'total_gb', elem->'summary'->'total_gb',
                    'slots_total', elem->'summary'->'slots_total',
                    'slots_used', elem->'summary'->'slots_used',
                    'max_capacity_gb', elem->'summary'->'max_capacity_gb'
                ),
                'modules', COALESCE((
                    SELECT jsonb_agg(jsonb_build_object(
                        'locator', m->'locator',
                        'capacity_gb', m->'capacity_gb',
                        'type', m->'type',
                        'speed_mhz', m->'speed_mhz',
                        'manufacturer', m->'manufacturer',
                        'form_factor', m->'form_factor'
                    ))
                    FROM jsonb_array_elements(COALESCE(elem->'modules', '[]'::JSONB)) m
                ), '[]'::JSONB)
            ))
            FROM jsonb_array_elements(COALESCE(snap->'ram', '[]'::JSONB)) elem
        ), '[]'::JSONB),
        'disks', COALESCE((
            SELECT jsonb_agg(jsonb_build_object(
                'physical_drives', COALESCE((
                    SELECT jsonb_agg(jsonb_build_object(
                        'model', d->'model',
                        'size_gb', d->'size_gb',
                        'interface', d->'interface',
                        'status', d->'status'
                    ))
                    FROM jsonb_array_elements(COALESCE(elem->'physical_drives', '[]'::JSONB)) d
                ), '[]'::JSONB),
                'smart_drives', COALESCE((
                    SELECT jsonb_agg(jsonb_build_object(
                        'name', s->'name',
                        'health_status', s->'health_status',
                        'media_type', s->'media_type',
                        'bus_type', s->'bus_type',
                        'size_gb', s->'size_gb'
                    ))
                    FROM jsonb_array_elements(COALESCE(elem->'smart_drives', '[]'::JSONB)) s
                ), '[]'::JSONB)
            ))
            FROM jsonb_array_elements(COALESCE(snap->'disks', '[]'::JSONB)) elem
        ), '[]'::JSONB),
        'gpus', COALESCE(snap->'gpus', CASE WHEN snap ? 'gpu' THEN jsonb_build_array(snap->'gpu') ELSE '[]'::JSONB END),
        'motherboard', jsonb_build_object(
            'manufacturer', snap->'motherboard'->'manufacturer',
            'product', snap->'motherboard'->'product',
            'system_manufacturer', snap->'motherboard'->'system_manufacturer',
            'system_model', snap->'motherboard'->'system_model',
            'system_family', snap->'motherboard'->'system_family'
        ),
        'bios', jsonb_build_object(
            'manufacturer', snap->'bios'->'manufacturer',
            'version', snap->'bios'->'version',
            'release_date', snap->'bios'->'release_date',
            'smbios_version', snap->'bios'->'smbios_version'
        ),
        'battery', jsonb_build_object(
            'available', snap->'battery'->'available',
            'health_pct', snap->'battery'->'health_pct',
            'cycle_count', snap->'battery'->'cycle_count',
            'chemistry', snap->'battery'->'chemistry',
            'design_capacity_mwh', snap->'battery'->'design_capacity_mwh',
            'full_charge_capacity_mwh', snap->'battery'->'full_charge_capacity_mwh'
        ),
        'security', COALESCE(snap->'security', '{}'::JSONB)
    );
$$;

CREATE OR REPLACE FUNCTION public.get_public_passport(p_device_id TEXT)
RETURNS JSONB
LANGUAGE plpgsql
STABLE
SECURITY DEFINER
SET search_path = public
AS $$
DECLARE
    dev_row    RECORD;
    scan_row   RECORD;
    score_row  RECORD;
    orig_snap  JSONB;
    curr_snap  JSONB;
    lc_json    JSONB;
    scans_json JSONB;
    has_tr     BOOLEAN;
BEGIN
    SELECT * INTO dev_row
    FROM public.device
    WHERE device_id = TRIM(p_device_id)
    LIMIT 1;

    IF NOT FOUND THEN
        RETURN NULL;
    END IF;

    SELECT * INTO scan_row
    FROM public.scans
    WHERE device_id = dev_row.device_id
    ORDER BY created_at DESC
    LIMIT 1;

    SELECT * INTO score_row
    FROM public.trust_scores
    WHERE device_id = dev_row.device_id
    ORDER BY created_at DESC
    LIMIT 1;

    SELECT EXISTS(
        SELECT 1 FROM public.ownership_transfers
        WHERE device_id = dev_row.device_id AND status = 'pending'
    ) INTO has_tr;

    orig_snap := COALESCE(
        NULLIF(dev_row.original_hardware, '{}'::JSONB),
        dev_row.baseline_snapshot,
        '{}'::JSONB
    );
    curr_snap := COALESCE(scan_row.snapshot, orig_snap);

    SELECT COALESCE(jsonb_agg(row_to_json(t)), '[]'::JSONB) INTO lc_json
    FROM (
        SELECT
            event_type,
            title,
            description,
            component,
            previous_value,
            new_value,
            part_changed,
            actor_role,
            organization,
            service_center_address,
            verification_status,
            verification_notes,
            verified_at,
            created_at
        FROM public.lifecycle_events
        WHERE device_id = dev_row.device_id
        ORDER BY created_at DESC
        LIMIT 50
    ) t;

    SELECT COALESCE(jsonb_agg(row_to_json(s)), '[]'::JSONB) INTO scans_json
    FROM (
        SELECT
            scan_type,
            jsonb_array_length(COALESCE(flags, '[]'::JSONB)) AS flag_count,
            flags,
            created_at
        FROM public.scans
        WHERE device_id = dev_row.device_id
        ORDER BY created_at DESC
        LIMIT 15
    ) s;

    RETURN jsonb_build_object(
        'device', jsonb_build_object(
            'device_id', dev_row.device_id,
            'nickname', dev_row.nickname,
            'manufacturer_name', dev_row.manufacturer_name,
            'brand', dev_row.brand,
            'model_name', dev_row.model_name,
            'manufacturing_date', dev_row.manufacturing_date,
            'manufacturing_location', dev_row.manufacturing_location,
            'warranty_months', dev_row.warranty_months,
            'warranty_expiry', dev_row.warranty_expiry,
            'warranty_terms', dev_row.warranty_terms,
            'verification_status', dev_row.verification_status,
            'lifecycle_stage', dev_row.lifecycle_stage,
            'is_claimed', (dev_row.owner_id IS NOT NULL),
            'has_pending_transfer', has_tr,
            'created_at', dev_row.created_at,
            'last_scan_at', dev_row.last_scan_at
        ),
        'original_hardware', public._sanitize_hw_snapshot(orig_snap),
        'hardware', public._sanitize_hw_snapshot(curr_snap),
        'latest_flags', COALESCE(scan_row.flags, '[]'::JSONB),
        'trust_score', CASE WHEN score_row.id IS NOT NULL THEN jsonb_build_object(
            'score', score_row.score,
            'health_score', score_row.health_score,
            'breakdown', score_row.breakdown,
            'rul_months', score_row.rul_months,
            'analysis', score_row.analysis,
            'created_at', score_row.created_at
        ) ELSE NULL END,
        'lifecycle_events', lc_json,
        'scan_history', scans_json
    );
END;
$$;

GRANT EXECUTE ON FUNCTION public.get_public_passport(TEXT) TO anon, authenticated;

-- E. Public Serial / Device ID Lookup (for Welcome screen & Claim flow)
CREATE OR REPLACE FUNCTION public.lookup_device_public(p_query TEXT)
RETURNS JSONB
LANGUAGE plpgsql
STABLE
SECURITY DEFINER
SET search_path = public
AS $$
DECLARE
    v_dev_id TEXT;
BEGIN
    SELECT device_id INTO v_dev_id
    FROM public.device
    WHERE LOWER(device_id) = LOWER(TRIM(p_query))
       OR LOWER(COALESCE(serial_number, '')) = LOWER(TRIM(p_query))
    LIMIT 1;

    IF v_dev_id IS NULL THEN
        RETURN jsonb_build_object('found', FALSE);
    END IF;

    RETURN jsonb_build_object(
        'found', TRUE,
        'device_id', v_dev_id,
        'passport', public.get_public_passport(v_dev_id)
    );
END;
$$;

GRANT EXECUTE ON FUNCTION public.lookup_device_public(TEXT) TO anon, authenticated;

-- ============================================================
-- 6. ROW-LEVEL SECURITY (RLS) POLICIES
-- ============================================================
ALTER TABLE user_profiles         ENABLE ROW LEVEL SECURITY;
ALTER TABLE device                ENABLE ROW LEVEL SECURITY;
ALTER TABLE device_claim_secrets  ENABLE ROW LEVEL SECURITY;
ALTER TABLE device_claims         ENABLE ROW LEVEL SECURITY;
ALTER TABLE ownership_transfers   ENABLE ROW LEVEL SECURITY;
ALTER TABLE registration_requests ENABLE ROW LEVEL SECURITY;
ALTER TABLE scans                 ENABLE ROW LEVEL SECURITY;
ALTER TABLE trust_scores          ENABLE ROW LEVEL SECURITY;
ALTER TABLE tamper_events         ENABLE ROW LEVEL SECURITY;
ALTER TABLE lifecycle_events      ENABLE ROW LEVEL SECURITY;

-- Drop legacy overly-permissive policies
DROP POLICY IF EXISTS "service_role_all" ON device;
DROP POLICY IF EXISTS "service_role_all" ON scans;
DROP POLICY IF EXISTS "service_role_all" ON trust_scores;
DROP POLICY IF EXISTS "service_role_all" ON tamper_events;

-- user_profiles
DROP POLICY IF EXISTS "profiles_select_own_or_admin" ON user_profiles;
DROP POLICY IF EXISTS "profiles_select_own" ON user_profiles;
CREATE POLICY "profiles_select_own" ON user_profiles
    FOR SELECT TO authenticated
    USING (id = auth.uid() OR public.current_user_role() = 'manufacturer');

DROP POLICY IF EXISTS "profiles_insert_own" ON user_profiles;
CREATE POLICY "profiles_insert_own" ON user_profiles
    FOR INSERT TO authenticated
    WITH CHECK (id = auth.uid() AND role IN ('owner', 'buyer'));

DROP POLICY IF EXISTS "profiles_update_own_non_role" ON user_profiles;
CREATE POLICY "profiles_update_own_non_role" ON user_profiles
    FOR UPDATE TO authenticated
    USING (id = auth.uid())
    WITH CHECK (id = auth.uid() AND role = public.current_user_role());

-- device (manufacturers and service partners can inspect all registered devices;
-- owners can only read their own device; write operations remain strictly role- and owner-restricted)
DROP POLICY IF EXISTS "device_select_authenticated" ON device;
CREATE POLICY "device_select_authenticated" ON device
    FOR SELECT TO authenticated
    USING (
        public.current_user_role() IN ('manufacturer', 'service_center', 'refurbisher', 'recycler')
        OR owner_id = auth.uid()
    );

DROP POLICY IF EXISTS "device_insert_authorized" ON device;
CREATE POLICY "device_insert_authorized" ON device
    FOR INSERT TO authenticated
    WITH CHECK (public.current_user_role() = 'manufacturer');

DROP POLICY IF EXISTS "device_update_authorized" ON device;
CREATE POLICY "device_update_authorized" ON device
    FOR UPDATE TO authenticated
    USING (
        public.current_user_role() IN ('manufacturer', 'service_center', 'refurbisher', 'recycler')
        OR owner_id = auth.uid()
    );

-- device_claim_secrets: no client policies (RPC only)

-- device_claims
DROP POLICY IF EXISTS "claims_select_authorized" ON device_claims;
CREATE POLICY "claims_select_authorized" ON device_claims
    FOR SELECT TO authenticated
    USING (claimed_by = auth.uid() OR public.current_user_role() = 'manufacturer');

-- ownership_transfers
DROP POLICY IF EXISTS "transfers_select_involved" ON ownership_transfers;
CREATE POLICY "transfers_select_involved" ON ownership_transfers
    FOR SELECT TO authenticated
    USING (
        from_owner_id = auth.uid()
        OR to_owner_id = auth.uid()
        OR (
            status = 'pending'
            AND (
                to_owner_email IS NULL
                OR LOWER(to_owner_email) = LOWER(COALESCE(auth.jwt()->>'email', ''))
            )
        )
    );

-- registration_requests (anyone can submit an unregistered device request; manufacturer views)
DROP POLICY IF EXISTS "reg_req_insert_any" ON registration_requests;
CREATE POLICY "reg_req_insert_any" ON registration_requests
    FOR INSERT TO anon, authenticated
    WITH CHECK (true);

DROP POLICY IF EXISTS "reg_req_select_authorized" ON registration_requests;
CREATE POLICY "reg_req_select_authorized" ON registration_requests
    FOR SELECT TO authenticated
    USING (
        requester_id = auth.uid()
        OR public.current_user_role() = 'manufacturer'
    );

DROP POLICY IF EXISTS "reg_req_update_authorized" ON registration_requests;
CREATE POLICY "reg_req_update_authorized" ON registration_requests
    FOR UPDATE TO authenticated
    USING (public.current_user_role() = 'manufacturer');

-- scans
DROP POLICY IF EXISTS "scans_select_authenticated" ON scans;
CREATE POLICY "scans_select_authenticated" ON scans
    FOR SELECT TO authenticated
    USING (
        public.current_user_role() IN ('manufacturer', 'service_center', 'refurbisher', 'recycler')
        OR EXISTS (
            SELECT 1 FROM public.device d
            WHERE d.device_id = scans.device_id
              AND d.owner_id = auth.uid()
        )
    );

DROP POLICY IF EXISTS "scans_insert_authorized" ON scans;
CREATE POLICY "scans_insert_authorized" ON scans
    FOR INSERT TO authenticated
    WITH CHECK (public.current_user_role() IN ('manufacturer', 'owner', 'service_center', 'refurbisher'));

-- trust_scores
DROP POLICY IF EXISTS "trust_scores_select_authenticated" ON trust_scores;
CREATE POLICY "trust_scores_select_authenticated" ON trust_scores
    FOR SELECT TO authenticated
    USING (
        public.current_user_role() IN ('manufacturer', 'service_center', 'refurbisher', 'recycler')
        OR EXISTS (
            SELECT 1 FROM public.device d
            WHERE d.device_id = trust_scores.device_id
              AND d.owner_id = auth.uid()
        )
    );

DROP POLICY IF EXISTS "trust_scores_insert_authorized" ON trust_scores;
CREATE POLICY "trust_scores_insert_authorized" ON trust_scores
    FOR INSERT TO authenticated
    WITH CHECK (public.current_user_role() IN ('manufacturer', 'owner', 'service_center', 'refurbisher'));

-- tamper_events
DROP POLICY IF EXISTS "tamper_events_select_authenticated" ON tamper_events;
CREATE POLICY "tamper_events_select_authenticated" ON tamper_events
    FOR SELECT TO authenticated
    USING (
        public.current_user_role() IN ('manufacturer', 'service_center', 'refurbisher', 'recycler')
        OR EXISTS (
            SELECT 1 FROM public.device d
            WHERE d.device_id = tamper_events.device_id
              AND d.owner_id = auth.uid()
        )
    );

DROP POLICY IF EXISTS "tamper_events_insert_authorized" ON tamper_events;
CREATE POLICY "tamper_events_insert_authorized" ON tamper_events
    FOR INSERT TO authenticated
    WITH CHECK (public.current_user_role() IN ('manufacturer', 'owner', 'service_center'));

DROP POLICY IF EXISTS "tamper_events_update_authorized" ON tamper_events;
CREATE POLICY "tamper_events_update_authorized" ON tamper_events
    FOR UPDATE TO authenticated
    USING (public.current_user_role() IN ('service_center', 'manufacturer'));

-- lifecycle_events (append-only: NO delete policy)
DROP POLICY IF EXISTS "lifecycle_select_authenticated" ON lifecycle_events;
CREATE POLICY "lifecycle_select_authenticated" ON lifecycle_events
    FOR SELECT TO authenticated
    USING (
        public.current_user_role() IN ('manufacturer', 'service_center', 'refurbisher', 'recycler')
        OR EXISTS (
            SELECT 1 FROM public.device d
            WHERE d.device_id = lifecycle_events.device_id
              AND d.owner_id = auth.uid()
        )
    );

DROP POLICY IF EXISTS "lifecycle_insert_role_based" ON lifecycle_events;
CREATE POLICY "lifecycle_insert_role_based" ON lifecycle_events
    FOR INSERT TO authenticated
    WITH CHECK (
        (event_type = 'registration' AND public.current_user_role() = 'manufacturer')
        OR (
            event_type IN ('hardware_upgrade', 'repair', 'component_replacement')
            AND (
                public.current_user_role() IN ('service_center', 'refurbisher', 'manufacturer')
                OR (
                    public.current_user_role() = 'owner'
                    AND EXISTS (
                        SELECT 1 FROM public.device d
                        WHERE d.device_id = lifecycle_events.device_id
                          AND d.owner_id = auth.uid()
                    )
                )
            )
            AND verification_status IN ('verification_pending', 'not_applicable')
        )
        OR (event_type = 'ownership_transfer' AND public.current_user_role() IN ('owner', 'refurbisher'))
        OR (event_type = 'refurbishment' AND public.current_user_role() IN ('refurbisher', 'service_center'))
        OR (event_type = 'recycling' AND public.current_user_role() = 'recycler')
        OR (event_type = 'rebaseline' AND public.current_user_role() IN ('manufacturer', 'service_center'))
    );

DROP POLICY IF EXISTS "lifecycle_update_verification" ON lifecycle_events;
CREATE POLICY "lifecycle_update_verification" ON lifecycle_events
    FOR UPDATE TO authenticated
    USING (
        public.current_user_role() IN ('service_center', 'manufacturer', 'refurbisher')
        OR (
            public.current_user_role() = 'owner'
            AND EXISTS (
                SELECT 1 FROM public.device d
                WHERE d.device_id = lifecycle_events.device_id
                  AND d.owner_id = auth.uid()
            )
        )
    )
    WITH CHECK (
        public.current_user_role() IN ('service_center', 'manufacturer', 'refurbisher')
        OR (
            public.current_user_role() = 'owner'
            AND EXISTS (
                SELECT 1 FROM public.device d
                WHERE d.device_id = lifecycle_events.device_id
                  AND d.owner_id = auth.uid()
            )
        )
    );

-- ============================================================
-- 7. THREE AI AGENTS (NEXT-BEST-ACTION, RECEIPT-TO-EVENT, WEEKLY DIGEST)
-- ============================================================
ALTER TABLE public.user_profiles
    ADD COLUMN IF NOT EXISTS preferred_language    TEXT    NOT NULL DEFAULT 'en'
        CHECK (preferred_language IN ('en', 'hi', 'mr'));
ALTER TABLE public.user_profiles
    ADD COLUMN IF NOT EXISTS weekly_digest_enabled BOOLEAN NOT NULL DEFAULT TRUE;
ALTER TABLE public.user_profiles
    ADD COLUMN IF NOT EXISTS digest_in_app_enabled BOOLEAN NOT NULL DEFAULT TRUE;
ALTER TABLE public.user_profiles
    ADD COLUMN IF NOT EXISTS digest_email_enabled  BOOLEAN NOT NULL DEFAULT FALSE;

CREATE TABLE IF NOT EXISTS public.receipt_uploads (
    id                           UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
    device_id                    TEXT        REFERENCES public.device(device_id) ON DELETE SET NULL,
    matched_device_id            TEXT        REFERENCES public.device(device_id) ON DELETE SET NULL,
    uploaded_by                  UUID        NOT NULL REFERENCES auth.users(id) ON DELETE CASCADE,
    file_name                    TEXT        NOT NULL,
    file_type                    TEXT        NOT NULL CHECK (file_type IN ('pdf', 'jpg', 'jpeg', 'png')),
    file_size_bytes              INTEGER     NOT NULL CHECK (file_size_bytes > 0),
    file_sha256                  TEXT        NOT NULL,
    processing_status            TEXT        NOT NULL DEFAULT 'extracted'
                                             CHECK (processing_status IN ('uploaded', 'extracted', 'confirmed', 'cancelled', 'failed')),
    extracted_data               JSONB       NOT NULL DEFAULT '{}',
    missing_fields               JSONB       NOT NULL DEFAULT '[]',
    confidence                   NUMERIC(4,3),
    confirmed_lifecycle_event_id UUID        REFERENCES public.lifecycle_events(id) ON DELETE SET NULL,
    error_message                TEXT,
    created_at                   TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    confirmed_at                 TIMESTAMPTZ
);

CREATE INDEX IF NOT EXISTS idx_receipt_uploads_user   ON public.receipt_uploads (uploaded_by, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_receipt_uploads_device ON public.receipt_uploads (device_id, created_at DESC);

CREATE TABLE IF NOT EXISTS public.next_best_actions (
    id                 UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
    device_id          TEXT        NOT NULL REFERENCES public.device(device_id) ON DELETE CASCADE,
    user_id            UUID        REFERENCES auth.users(id) ON DELETE CASCADE,
    action_key         TEXT        NOT NULL,
    priority           TEXT        NOT NULL CHECK (priority IN ('high', 'medium', 'low')),
    language           TEXT        NOT NULL DEFAULT 'en' CHECK (language IN ('en', 'hi', 'mr')),
    recommended_action TEXT        NOT NULL,
    reason             TEXT        NOT NULL,
    cta_label          TEXT        NOT NULL,
    cta_target         TEXT        NOT NULL,
    source             TEXT        NOT NULL DEFAULT 'local',
    context_snapshot   JSONB       NOT NULL DEFAULT '{}',
    created_at         TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_nba_device_created ON public.next_best_actions (device_id, created_at DESC);

CREATE TABLE IF NOT EXISTS public.weekly_digests (
    id                     UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id                UUID        NOT NULL REFERENCES auth.users(id) ON DELETE CASCADE,
    device_id              TEXT        NOT NULL REFERENCES public.device(device_id) ON DELETE CASCADE,
    period_key             TEXT        NOT NULL,
    content_fingerprint    TEXT        NOT NULL,
    language               TEXT        NOT NULL DEFAULT 'en' CHECK (language IN ('en', 'hi', 'mr')),
    title                  TEXT        NOT NULL,
    bullets                JSONB       NOT NULL DEFAULT '[]',
    recommended_action     TEXT        NOT NULL,
    has_meaningful_changes BOOLEAN     NOT NULL DEFAULT TRUE,
    in_app_status          TEXT        NOT NULL DEFAULT 'unread'
                                       CHECK (in_app_status IN ('unread', 'read', 'skipped')),
    email_status           TEXT        NOT NULL DEFAULT 'skipped'
                                       CHECK (email_status IN ('sent', 'failed', 'skipped', 'not_configured')),
    email_error            TEXT,
    source                 TEXT        NOT NULL DEFAULT 'local',
    created_at             TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    read_at                TIMESTAMPTZ,
    UNIQUE (user_id, device_id, period_key)
);

CREATE INDEX IF NOT EXISTS idx_weekly_digests_user ON public.weekly_digests (user_id, created_at DESC);

ALTER TABLE public.receipt_uploads   ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.next_best_actions ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.weekly_digests    ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS "receipt_uploads_select_own" ON public.receipt_uploads;
CREATE POLICY "receipt_uploads_select_own" ON public.receipt_uploads
    FOR SELECT TO authenticated
    USING (uploaded_by = auth.uid());

DROP POLICY IF EXISTS "receipt_uploads_insert_own" ON public.receipt_uploads;
CREATE POLICY "receipt_uploads_insert_own" ON public.receipt_uploads
    FOR INSERT TO authenticated
    WITH CHECK (uploaded_by = auth.uid());

DROP POLICY IF EXISTS "receipt_uploads_update_own" ON public.receipt_uploads;
CREATE POLICY "receipt_uploads_update_own" ON public.receipt_uploads
    FOR UPDATE TO authenticated
    USING (uploaded_by = auth.uid())
    WITH CHECK (uploaded_by = auth.uid());

DROP POLICY IF EXISTS "nba_select_authorized" ON public.next_best_actions;
CREATE POLICY "nba_select_authorized" ON public.next_best_actions
    FOR SELECT TO authenticated
    USING (
        user_id = auth.uid()
        OR public.current_user_role() IN ('manufacturer', 'service_center', 'refurbisher', 'recycler')
        OR EXISTS (
            SELECT 1 FROM public.device d
            WHERE d.device_id = next_best_actions.device_id
              AND d.owner_id = auth.uid()
        )
    );

DROP POLICY IF EXISTS "weekly_digests_select_own" ON public.weekly_digests;
CREATE POLICY "weekly_digests_select_own" ON public.weekly_digests
    FOR SELECT TO authenticated
    USING (user_id = auth.uid());

DROP POLICY IF EXISTS "weekly_digests_update_own" ON public.weekly_digests;
CREATE POLICY "weekly_digests_update_own" ON public.weekly_digests
    FOR UPDATE TO authenticated
    USING (user_id = auth.uid())
    WITH CHECK (user_id = auth.uid());

GRANT SELECT, INSERT, UPDATE ON public.receipt_uploads   TO authenticated;
GRANT SELECT                 ON public.next_best_actions TO authenticated;
GRANT SELECT, UPDATE         ON public.weekly_digests    TO authenticated;

GRANT ALL ON public.receipt_uploads   TO service_role;
GRANT ALL ON public.next_best_actions TO service_role;
GRANT ALL ON public.weekly_digests    TO service_role;

-- ============================================================
-- 8. ESP-12E PHYSICAL TAMPER SENSOR INTEGRATION
-- ============================================================
CREATE TABLE IF NOT EXISTS public.tamper_sensors (
    id                UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
    sensor_id         TEXT        NOT NULL UNIQUE,
    device_id         TEXT        NOT NULL REFERENCES public.device(device_id) ON DELETE CASCADE,
    owner_id          UUID        NOT NULL REFERENCES auth.users(id) ON DELETE CASCADE,
    port_name         TEXT        NOT NULL DEFAULT 'auto',
    baud_rate         INTEGER     NOT NULL DEFAULT 115200,
    connection_status TEXT        NOT NULL DEFAULT 'not_configured'
                                  CHECK (connection_status IN ('connected', 'disconnected', 'reconnecting', 'error', 'not_configured')),
    enclosure_state   TEXT        NOT NULL DEFAULT 'unknown'
                                  CHECK (enclosure_state IN ('closed', 'tampered', 'unknown')),
    polarity_verified BOOLEAN     NOT NULL DEFAULT FALSE,
    last_seen_at      TIMESTAMPTZ,
    last_event_at     TIMESTAMPTZ,
    created_at        TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at        TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_tamper_sensors_device ON public.tamper_sensors (device_id);
CREATE INDEX IF NOT EXISTS idx_tamper_sensors_owner  ON public.tamper_sensors (owner_id);

ALTER TABLE public.tamper_events ADD COLUMN IF NOT EXISTS sensor_id                TEXT;
ALTER TABLE public.tamper_events ADD COLUMN IF NOT EXISTS sensor_connection_status TEXT;
ALTER TABLE public.tamper_events ADD COLUMN IF NOT EXISTS processing_status        TEXT NOT NULL DEFAULT 'completed';
ALTER TABLE public.tamper_events ADD COLUMN IF NOT EXISTS verification_outcome     TEXT;
ALTER TABLE public.tamper_events ADD COLUMN IF NOT EXISTS is_simulated             BOOLEAN NOT NULL DEFAULT FALSE;
ALTER TABLE public.tamper_events ADD COLUMN IF NOT EXISTS external_event_key       TEXT;

CREATE UNIQUE INDEX IF NOT EXISTS idx_tamper_events_ext_key
    ON public.tamper_events (external_event_key)
    WHERE external_event_key IS NOT NULL AND external_event_key <> '';

ALTER TABLE public.tamper_sensors ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS "tamper_sensors_select_authorized" ON public.tamper_sensors;
CREATE POLICY "tamper_sensors_select_authorized" ON public.tamper_sensors
    FOR SELECT TO authenticated
    USING (
        owner_id = auth.uid()
        OR public.current_user_role() IN ('manufacturer', 'service_center', 'refurbisher', 'recycler')
    );

DROP POLICY IF EXISTS "tamper_sensors_insert_authorized" ON public.tamper_sensors;
CREATE POLICY "tamper_sensors_insert_authorized" ON public.tamper_sensors
    FOR INSERT TO authenticated
    WITH CHECK (
        owner_id = auth.uid()
        AND (
            public.current_user_role() IN ('manufacturer', 'service_center', 'refurbisher')
            OR EXISTS (
                SELECT 1 FROM public.device d
                WHERE d.device_id = tamper_sensors.device_id
                  AND d.owner_id = auth.uid()
            )
        )
    );

DROP POLICY IF EXISTS "tamper_sensors_update_authorized" ON public.tamper_sensors;
CREATE POLICY "tamper_sensors_update_authorized" ON public.tamper_sensors
    FOR UPDATE TO authenticated
    USING (
        owner_id = auth.uid()
        OR public.current_user_role() IN ('manufacturer', 'service_center')
    )
    WITH CHECK (
        owner_id = auth.uid()
        OR public.current_user_role() IN ('manufacturer', 'service_center')
    );

DROP POLICY IF EXISTS "tamper_sensors_delete_own" ON public.tamper_sensors;
CREATE POLICY "tamper_sensors_delete_own" ON public.tamper_sensors
    FOR DELETE TO authenticated
    USING (owner_id = auth.uid());

GRANT SELECT, INSERT, UPDATE, DELETE ON public.tamper_sensors TO authenticated;
GRANT ALL ON public.tamper_sensors TO service_role;
