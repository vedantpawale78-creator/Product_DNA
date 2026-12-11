-- Migration 008: ESP-12E Physical Tamper Sensor Integration
-- Strictly additive & backward-compatible. Preserves all existing tables and records.

-- 1. Persistent sensor-to-device binding table (supports multiple sensors & devices)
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

-- 2. Additive columns on tamper_events for physical sensor metadata, verification outcome,
--    processing status, simulation labeling, and duplicate-event protection
ALTER TABLE public.tamper_events ADD COLUMN IF NOT EXISTS sensor_id                TEXT;
ALTER TABLE public.tamper_events ADD COLUMN IF NOT EXISTS sensor_connection_status TEXT;
ALTER TABLE public.tamper_events ADD COLUMN IF NOT EXISTS processing_status        TEXT NOT NULL DEFAULT 'completed';
ALTER TABLE public.tamper_events ADD COLUMN IF NOT EXISTS verification_outcome     TEXT;
ALTER TABLE public.tamper_events ADD COLUMN IF NOT EXISTS is_simulated             BOOLEAN NOT NULL DEFAULT FALSE;
ALTER TABLE public.tamper_events ADD COLUMN IF NOT EXISTS external_event_key       TEXT;

CREATE UNIQUE INDEX IF NOT EXISTS idx_tamper_events_ext_key
    ON public.tamper_events (external_event_key)
    WHERE external_event_key IS NOT NULL AND external_event_key <> '';

-- 3. Row Level Security & Privileges on tamper_sensors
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
