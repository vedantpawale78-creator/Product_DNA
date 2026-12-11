-- Migration 005: Explicit Table & Function Privileges for PostgREST + RLS
-- Fixes "permission denied for table device" (PostgreSQL 42501) on new Supabase projects.

GRANT USAGE ON SCHEMA public TO anon, authenticated, service_role;

GRANT SELECT, INSERT, UPDATE ON public.user_profiles TO authenticated;
GRANT SELECT, INSERT, UPDATE ON public.device TO authenticated;
GRANT SELECT ON public.device_claims TO authenticated;
GRANT SELECT ON public.ownership_transfers TO authenticated;
GRANT INSERT ON public.registration_requests TO anon, authenticated;
GRANT SELECT, UPDATE ON public.registration_requests TO authenticated;
GRANT SELECT, INSERT ON public.scans TO authenticated;
GRANT SELECT, INSERT ON public.trust_scores TO authenticated;
GRANT SELECT, INSERT, UPDATE ON public.tamper_events TO authenticated;
GRANT SELECT, INSERT, UPDATE ON public.lifecycle_events TO authenticated;
GRANT SELECT, INSERT ON public.device_health_history TO authenticated;
GRANT SELECT, INSERT ON public.component_health_predictions TO authenticated;
GRANT SELECT, INSERT, UPDATE ON public.maintenance_recommendations TO authenticated;
GRANT SELECT, INSERT ON public.diagnostic_reports TO authenticated;

GRANT ALL ON ALL TABLES IN SCHEMA public TO service_role;
GRANT ALL ON ALL SEQUENCES IN SCHEMA public TO service_role;

GRANT EXECUTE ON FUNCTION public.current_user_role() TO authenticated;
GRANT EXECUTE ON FUNCTION public.can_access_private_device_analytics(TEXT) TO authenticated;
