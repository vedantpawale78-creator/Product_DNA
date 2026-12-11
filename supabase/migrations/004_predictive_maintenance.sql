-- Migration 004: AI Predictive Maintenance, Historical Health Tracking & Diagnostic Reports
-- Safe incremental migration preserving all existing tables, rows, and public QR passport flows.

-- ============================================================
-- 1. DEVICE HEALTH HISTORY (Time-Series Snapshots)
-- ============================================================
CREATE TABLE IF NOT EXISTS device_health_history (
    id                  UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
    device_id           TEXT        NOT NULL REFERENCES device(device_id) ON DELETE CASCADE,
    scan_id             UUID        REFERENCES scans(id) ON DELETE SET NULL,
    recorded_at         TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    battery_health_pct  NUMERIC(5,2),
    battery_cycle_count INTEGER,
    battery_temperature NUMERIC(5,2),
    ssd_wear_pct        NUMERIC(5,2),
    ssd_health_status   TEXT,
    storage_usage_pct   NUMERIC(5,2),
    cpu_temperature     NUMERIC(5,2),
    gpu_temperature     NUMERIC(5,2),
    cpu_utilization     NUMERIC(5,2),
    memory_utilization  NUMERIC(5,2),
    health_score        INTEGER     CHECK (health_score IS NULL OR (health_score BETWEEN 0 AND 100)),
    trust_score         INTEGER     CHECK (trust_score IS NULL OR (trust_score BETWEEN 0 AND 100)),
    device_age_months   NUMERIC(7,2),
    additional_metrics  JSONB       NOT NULL DEFAULT '{}'
);

CREATE INDEX IF NOT EXISTS idx_dhh_device_recorded
    ON device_health_history (device_id, recorded_at DESC);

CREATE UNIQUE INDEX IF NOT EXISTS idx_dhh_unique_scan
    ON device_health_history (scan_id)
    WHERE scan_id IS NOT NULL;

-- ============================================================
-- 2. COMPONENT HEALTH PREDICTIONS
-- ============================================================
CREATE TABLE IF NOT EXISTS component_health_predictions (
    id                       UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
    device_id                TEXT        NOT NULL REFERENCES device(device_id) ON DELETE CASCADE,
    scan_id                  UUID        REFERENCES scans(id) ON DELETE SET NULL,
    component_type           TEXT        NOT NULL CHECK (component_type IN ('battery', 'ssd', 'storage', 'cpu', 'gpu', 'ram', 'overall')),
    prediction_type          TEXT        NOT NULL,
    predicted_at             TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    prediction_horizon_days  INTEGER     NOT NULL DEFAULT 90,
    predicted_health         NUMERIC(6,2),
    failure_probability      NUMERIC(5,4) CHECK (failure_probability IS NULL OR (failure_probability >= 0 AND failure_probability <= 1)),
    risk_level               TEXT        NOT NULL DEFAULT 'unknown'
                                         CHECK (risk_level IN ('low', 'moderate', 'high', 'critical', 'unavailable', 'unknown')),
    confidence               NUMERIC(5,4),
    model_name               TEXT        NOT NULL,
    model_version            TEXT        NOT NULL,
    prediction_details       JSONB       NOT NULL DEFAULT '{}',
    created_at               TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_chp_device_created
    ON component_health_predictions (device_id, created_at DESC);

CREATE INDEX IF NOT EXISTS idx_chp_device_component
    ON component_health_predictions (device_id, component_type, created_at DESC);

-- ============================================================
-- 3. MAINTENANCE RECOMMENDATIONS
-- ============================================================
CREATE TABLE IF NOT EXISTS maintenance_recommendations (
    id                  UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
    device_id           TEXT        NOT NULL REFERENCES device(device_id) ON DELETE CASCADE,
    scan_id             UUID        REFERENCES scans(id) ON DELETE SET NULL,
    component_type      TEXT        NOT NULL,
    recommendation_type TEXT        NOT NULL,
    priority            TEXT        NOT NULL DEFAULT 'medium'
                                    CHECK (priority IN ('low', 'medium', 'high', 'critical')),
    description         TEXT        NOT NULL,
    predicted_risk      NUMERIC(5,4),
    recommended_action  TEXT        NOT NULL,
    status              TEXT        NOT NULL DEFAULT 'open'
                                    CHECK (status IN ('open', 'acknowledged', 'scheduled', 'resolved', 'dismissed')),
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    resolved_at         TIMESTAMPTZ
);

CREATE INDEX IF NOT EXISTS idx_mr_device_status_created
    ON maintenance_recommendations (device_id, status, created_at DESC);

-- ============================================================
-- 4. DIAGNOSTIC REPORTS (Versioned AI / Template Reports)
-- ============================================================
CREATE TABLE IF NOT EXISTS diagnostic_reports (
    id                 UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
    device_id          TEXT        NOT NULL REFERENCES device(device_id) ON DELETE CASCADE,
    scan_id            UUID        REFERENCES scans(id) ON DELETE SET NULL,
    overall_rul_months NUMERIC(6,2),
    health_score       INTEGER,
    trust_score        INTEGER,
    degradation_status TEXT,
    prediction_mode    TEXT        NOT NULL DEFAULT 'initial_estimation',
    jev_available      BOOLEAN     NOT NULL DEFAULT FALSE,
    llm_engine         TEXT        NOT NULL DEFAULT 'local_template',
    report_text        TEXT        NOT NULL DEFAULT '',
    report_sections    JSONB       NOT NULL DEFAULT '{}',
    jev_decisions      JSONB       NOT NULL DEFAULT '{}',
    created_at         TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_dr_device_created
    ON diagnostic_reports (device_id, created_at DESC);

-- ============================================================
-- 5. OWNERSHIP-SCOPED ROW LEVEL SECURITY POLICIES
--    Keeps private predictive analytics separate from public QR passports.
-- ============================================================
CREATE OR REPLACE FUNCTION public.can_access_private_device_analytics(p_device_id TEXT)
RETURNS BOOLEAN
LANGUAGE sql
STABLE
SECURITY DEFINER
SET search_path = public
AS $$
    SELECT EXISTS (
        SELECT 1
        FROM public.device d
        WHERE d.device_id = p_device_id
          AND (
              d.owner_id = auth.uid()
              OR (public.current_user_role() = 'manufacturer' AND d.manufacturer_id = auth.uid())
              OR public.current_user_role() IN ('service_center', 'refurbisher')
          )
    );
$$;

ALTER TABLE device_health_history        ENABLE ROW LEVEL SECURITY;
ALTER TABLE component_health_predictions ENABLE ROW LEVEL SECURITY;
ALTER TABLE maintenance_recommendations  ENABLE ROW LEVEL SECURITY;
ALTER TABLE diagnostic_reports           ENABLE ROW LEVEL SECURITY;

-- device_health_history
DROP POLICY IF EXISTS "dhh_select_authorized" ON device_health_history;
CREATE POLICY "dhh_select_authorized" ON device_health_history
    FOR SELECT TO authenticated
    USING (public.can_access_private_device_analytics(device_id));

DROP POLICY IF EXISTS "dhh_insert_authorized" ON device_health_history;
CREATE POLICY "dhh_insert_authorized" ON device_health_history
    FOR INSERT TO authenticated
    WITH CHECK (public.can_access_private_device_analytics(device_id));

-- component_health_predictions
DROP POLICY IF EXISTS "chp_select_authorized" ON component_health_predictions;
CREATE POLICY "chp_select_authorized" ON component_health_predictions
    FOR SELECT TO authenticated
    USING (public.can_access_private_device_analytics(device_id));

DROP POLICY IF EXISTS "chp_insert_authorized" ON component_health_predictions;
CREATE POLICY "chp_insert_authorized" ON component_health_predictions
    FOR INSERT TO authenticated
    WITH CHECK (public.can_access_private_device_analytics(device_id));

-- maintenance_recommendations
DROP POLICY IF EXISTS "mr_select_authorized" ON maintenance_recommendations;
CREATE POLICY "mr_select_authorized" ON maintenance_recommendations
    FOR SELECT TO authenticated
    USING (public.can_access_private_device_analytics(device_id));

DROP POLICY IF EXISTS "mr_insert_authorized" ON maintenance_recommendations;
CREATE POLICY "mr_insert_authorized" ON maintenance_recommendations
    FOR INSERT TO authenticated
    WITH CHECK (public.can_access_private_device_analytics(device_id));

DROP POLICY IF EXISTS "mr_update_authorized" ON maintenance_recommendations;
CREATE POLICY "mr_update_authorized" ON maintenance_recommendations
    FOR UPDATE TO authenticated
    USING (public.can_access_private_device_analytics(device_id))
    WITH CHECK (public.can_access_private_device_analytics(device_id));

-- diagnostic_reports
DROP POLICY IF EXISTS "dr_select_authorized" ON diagnostic_reports;
CREATE POLICY "dr_select_authorized" ON diagnostic_reports
    FOR SELECT TO authenticated
    USING (public.can_access_private_device_analytics(device_id));

DROP POLICY IF EXISTS "dr_insert_authorized" ON diagnostic_reports;
CREATE POLICY "dr_insert_authorized" ON diagnostic_reports
    FOR INSERT TO authenticated
    WITH CHECK (public.can_access_private_device_analytics(device_id));

GRANT USAGE ON SCHEMA public TO anon, authenticated, service_role;
GRANT SELECT, INSERT ON public.device_health_history TO authenticated;
GRANT SELECT, INSERT ON public.component_health_predictions TO authenticated;
GRANT SELECT, INSERT, UPDATE ON public.maintenance_recommendations TO authenticated;
GRANT SELECT, INSERT ON public.diagnostic_reports TO authenticated;
GRANT ALL ON public.device_health_history, public.component_health_predictions, public.maintenance_recommendations, public.diagnostic_reports TO service_role;
GRANT EXECUTE ON FUNCTION public.can_access_private_device_analytics(TEXT) TO authenticated;
