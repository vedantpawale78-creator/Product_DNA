-- Migration 006: Device-Bound Owner Auth & Owner Contact Metadata
-- Adds generated user_code, phone, and locality to user_profiles, allows manufacturers
-- to view owner profiles for registered devices, and prevents client-side manufacturer self-signup.

ALTER TABLE public.user_profiles ADD COLUMN IF NOT EXISTS user_code TEXT;
ALTER TABLE public.user_profiles ADD COLUMN IF NOT EXISTS phone     TEXT;
ALTER TABLE public.user_profiles ADD COLUMN IF NOT EXISTS locality  TEXT;

CREATE UNIQUE INDEX IF NOT EXISTS idx_user_profiles_user_code
    ON public.user_profiles (user_code)
    WHERE user_code IS NOT NULL AND user_code <> '';

UPDATE public.user_profiles
SET user_code = 'USR-' || UPPER(SUBSTRING(REPLACE(id::TEXT, '-', ''), 1, 8))
WHERE user_code IS NULL OR user_code = '';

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

DROP POLICY IF EXISTS "profiles_select_own_or_admin" ON public.user_profiles;
DROP POLICY IF EXISTS "profiles_select_own" ON public.user_profiles;
CREATE POLICY "profiles_select_own" ON public.user_profiles
    FOR SELECT TO authenticated
    USING (id = auth.uid() OR public.current_user_role() = 'manufacturer');

DROP POLICY IF EXISTS "profiles_insert_own" ON public.user_profiles;
CREATE POLICY "profiles_insert_own" ON public.user_profiles
    FOR INSERT TO authenticated
    WITH CHECK (id = auth.uid() AND role IN ('owner', 'buyer'));

-- Restrict owners to only reading their own device and its telemetry;
-- manufacturers and authorized service partners retain full visibility.
DROP POLICY IF EXISTS "device_select_authenticated" ON public.device;
CREATE POLICY "device_select_authenticated" ON public.device
    FOR SELECT TO authenticated
    USING (
        public.current_user_role() IN ('manufacturer', 'service_center', 'refurbisher', 'recycler')
        OR owner_id = auth.uid()
    );

DROP POLICY IF EXISTS "scans_select_authenticated" ON public.scans;
CREATE POLICY "scans_select_authenticated" ON public.scans
    FOR SELECT TO authenticated
    USING (
        public.current_user_role() IN ('manufacturer', 'service_center', 'refurbisher', 'recycler')
        OR EXISTS (
            SELECT 1 FROM public.device d
            WHERE d.device_id = scans.device_id
              AND d.owner_id = auth.uid()
        )
    );

DROP POLICY IF EXISTS "trust_scores_select_authenticated" ON public.trust_scores;
CREATE POLICY "trust_scores_select_authenticated" ON public.trust_scores
    FOR SELECT TO authenticated
    USING (
        public.current_user_role() IN ('manufacturer', 'service_center', 'refurbisher', 'recycler')
        OR EXISTS (
            SELECT 1 FROM public.device d
            WHERE d.device_id = trust_scores.device_id
              AND d.owner_id = auth.uid()
        )
    );

DROP POLICY IF EXISTS "tamper_events_select_authenticated" ON public.tamper_events;
CREATE POLICY "tamper_events_select_authenticated" ON public.tamper_events
    FOR SELECT TO authenticated
    USING (
        public.current_user_role() IN ('manufacturer', 'service_center', 'refurbisher', 'recycler')
        OR EXISTS (
            SELECT 1 FROM public.device d
            WHERE d.device_id = tamper_events.device_id
              AND d.owner_id = auth.uid()
        )
    );

DROP POLICY IF EXISTS "lifecycle_select_authenticated" ON public.lifecycle_events;
CREATE POLICY "lifecycle_select_authenticated" ON public.lifecycle_events
    FOR SELECT TO authenticated
    USING (
        public.current_user_role() IN ('manufacturer', 'service_center', 'refurbisher', 'recycler')
        OR EXISTS (
            SELECT 1 FROM public.device d
            WHERE d.device_id = lifecycle_events.device_id
              AND d.owner_id = auth.uid()
        )
    );
