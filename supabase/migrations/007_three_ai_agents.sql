-- Migration 007: Three AI Agents (Next-Best-Action, Receipt-to-Event, Weekly Digest & Multilingual Preferences)
-- Strictly additive & backward-compatible. Does not alter or drop any existing columns or data.

-- 1. User language & weekly digest notification preferences (additive on user_profiles)
ALTER TABLE public.user_profiles
    ADD COLUMN IF NOT EXISTS preferred_language    TEXT    NOT NULL DEFAULT 'en'
        CHECK (preferred_language IN ('en', 'hi', 'mr'));
ALTER TABLE public.user_profiles
    ADD COLUMN IF NOT EXISTS weekly_digest_enabled BOOLEAN NOT NULL DEFAULT TRUE;
ALTER TABLE public.user_profiles
    ADD COLUMN IF NOT EXISTS digest_in_app_enabled BOOLEAN NOT NULL DEFAULT TRUE;
ALTER TABLE public.user_profiles
    ADD COLUMN IF NOT EXISTS digest_email_enabled  BOOLEAN NOT NULL DEFAULT FALSE;

-- 2. Receipt uploads & AI extraction metadata (never creates lifecycle_events without confirmation)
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

-- 3. Next-Best-Action Agent history / audit records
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

-- 4. Weekly Digest Agent records & notification delivery status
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

-- 5. Row Level Security & Table Privileges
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
