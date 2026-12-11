// src/App.tsx
import { useEffect, useState, useCallback, useMemo, useRef } from 'react';
import {
  RefreshCw,
  Shield,
  ShieldAlert,
  Cpu,
  HardDrive,
  Battery,
  Activity,
  CheckCircle2,
  AlertTriangle,
  ShieldCheck,
  Home,
  QrCode,
  History,
  CircuitBoard,
  Fingerprint,
  Zap,
  Clock,
  ChevronRight,
  MemoryStick,
  AlertCircle,
  BatteryCharging,
  Sparkles,
  UserCheck,
  Monitor,
  WifiOff,
  Factory,
  Search,
} from 'lucide-react';
import {
  supabase,
  isSupabaseConfigured,
  AGENT_API_URL,
  ROLE_LABELS,
  verificationStatusMeta,
  canRegisterDevice,
  canRunScan,
} from './lib/supabase';
import type {
  Device,
  Scan,
  TrustScore,
  TamperEvent,
  LifecycleEvent,
  OwnershipTransfer,
  RegistrationRequest,
  UserProfile,
  HardwareSnapshot,
  Flag,
  PublicPassport,
  NemotronCapabilities,
  ResaleSummaryResponse,
  DeviceOwnerInfo,
  UserAgentPreferences,
  TamperSensorStatus,
} from './types';
import { WelcomeScreen } from './components/WelcomeScreen';
import { ManufacturerDashboard } from './components/ManufacturerDashboard';
import { HardwareInventory } from './components/HardwareInventory';
import { LifecyclePanel } from './components/LifecyclePanel';
import { ScansAndTamperPanel } from './components/ScansAndTamperPanel';
import { AuthPanel } from './components/AuthPanel';
import { QrCodeCard } from './components/QrCodeCard';
import { PublicPassportView } from './components/PublicPassportView';
import { ResaleCertificate } from './components/ResaleCertificate';
import { NextBestActionCard } from './components/NextBestActionCard';
import { WeeklyDigestCard } from './components/WeeklyDigestCard';
import { PhysicalTamperSection } from './components/PhysicalTamperSection';

type NavTab =
  | 'welcome'
  | 'overview'
  | 'hardware'
  | 'passport'
  | 'lifecycle'
  | 'scans'
  | 'manufacturer'
  | 'account';

function fmt(val: number | null | undefined, unit = '', decimals = 1): string {
  if (val == null) return '—';
  return `${Number(val).toFixed(decimals)}${unit}`;
}

function scoreColor(val: number): string {
  if (val >= 85) return 'var(--success)';
  if (val >= 65) return 'var(--warning)';
  return 'var(--danger)';
}

function scoreGrade(val: number): string {
  if (val >= 90) return 'Excellent';
  if (val >= 80) return 'Good';
  if (val >= 65) return 'Fair';
  return 'Poor';
}

function ProgressBar({ value, color }: { value: number; color: string }) {
  return (
    <div className="progress-track">
      <div
        className="progress-fill"
        style={{ width: `${Math.min(100, Math.max(0, value))}%`, background: color }}
      />
    </div>
  );
}

function Badge({
  text,
  type = 'info',
}: {
  text: string;
  type?: 'success' | 'warning' | 'danger' | 'info' | 'muted' | 'purple';
}) {
  return <span className={`badge badge-${type}`}>{text}</span>;
}

function ArcGauge({
  value,
  label,
  sub,
  size = 120,
  unit = '',
}: {
  value: number;
  label: string;
  sub?: string;
  size?: number;
  unit?: string;
}) {
  const r = size * 0.38;
  const cx = size / 2;
  const cy = size * 0.58;
  const circ = Math.PI * r;
  const offset = circ - (Math.min(100, Math.max(0, value)) / 100) * circ;
  const color = scoreColor(value);

  return (
    <div className="arc-gauge" style={{ width: size, textAlign: 'center' }}>
      <svg width={size} height={size * 0.65} viewBox={`0 0 ${size} ${size * 0.65}`} style={{ overflow: 'visible' }}>
        <path
          d={`M ${cx - r} ${cy} A ${r} ${r} 0 0 1 ${cx + r} ${cy}`}
          fill="none"
          stroke="rgba(255,255,255,0.06)"
          strokeWidth="8"
          strokeLinecap="round"
        />
        <path
          d={`M ${cx - r} ${cy} A ${r} ${r} 0 0 1 ${cx + r} ${cy}`}
          fill="none"
          stroke={color}
          strokeWidth="8"
          strokeLinecap="round"
          strokeDasharray={circ}
          strokeDashoffset={offset}
          style={{ transition: 'stroke-dashoffset 0.8s ease, stroke 0.3s ease' }}
        />
        <text x={cx} y={cy - 4} textAnchor="middle" fill={color} style={{ fontSize: size * 0.2, fontWeight: 800 }}>
          {Math.round(value)}
          {unit}
        </text>
        <text
          x={cx}
          y={cy + 12}
          textAnchor="middle"
          fill="rgba(255,255,255,0.45)"
          style={{ fontSize: size * 0.085, textTransform: 'uppercase', letterSpacing: 1 }}
        >
          {label}
        </text>
      </svg>
      {sub && <div style={{ fontSize: 11, color: 'var(--text-muted)', marginTop: 4 }}>{sub}</div>}
    </div>
  );
}

function FlagRow({ flag }: { flag: Flag }) {
  const sev = flag.severity || 'info';
  const icon = sev === 'critical' ? <AlertCircle size={14} /> : <AlertTriangle size={14} />;
  return (
    <div className={`flag-row flag-${sev}`}>
      <span className="flag-icon">{icon}</span>
      <div className="flag-body">
        <span className="flag-component">
          {flag.component?.toUpperCase()} {flag.change_kind ? `· ${flag.change_kind.toUpperCase()}` : ''}
        </span>
        <span className="flag-msg">{flag.message}</span>
      </div>
      {flag.baseline_value && (
        <div className="flag-diff">
          <span className="flag-diff-base">{flag.baseline_value}</span>
          <ChevronRight size={10} />
          <span className="flag-diff-curr">{flag.current_value}</span>
        </div>
      )}
    </div>
  );
}

export default function App() {
  const passportQueryId = useMemo(() => {
    if (typeof window === 'undefined') return null;
    return new URLSearchParams(window.location.search).get('passport');
  }, []);

  const [publicPreviewId, setPublicPreviewId] = useState<string | null>(passportQueryId);
  const [devices, setDevices] = useState<Device[]>([]);
  const [selectedDeviceId, setSelectedDeviceId] = useState<string | null>(null);
  const [scans, setScans] = useState<Scan[]>([]);
  const [latestScore, setLatestScore] = useState<TrustScore | null>(null);
  const [tamperEvents, setTamperEvents] = useState<TamperEvent[]>([]);
  const [lifecycleEvents, setLifecycleEvents] = useState<LifecycleEvent[]>([]);
  const [pendingTransfer, setPendingTransfer] = useState<OwnershipTransfer | null>(null);
  const [regRequests, setRegRequests] = useState<RegistrationRequest[]>([]);
  const [ownersById, setOwnersById] = useState<Record<string, DeviceOwnerInfo>>({});
  const [profile, setProfile] = useState<UserProfile | null>(null);
  const [accessToken, setAccessToken] = useState<string | null>(null);

  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [scanning, setScanning] = useState(false);
  const [scanStatus, setScanStatus] = useState<string | null>(null);
  const [connectionError, setConnectionError] = useState<string | null>(null);
  const [localLiveSnap, setLocalLiveSnap] = useState<HardwareSnapshot | null>(null);
  const [activeNav, setActiveNav] = useState<NavTab>('welcome');
  const [nemotronCaps, setNemotronCaps] = useState<NemotronCapabilities | null>(null);
  const [agentPrefs, setAgentPrefs] = useState<UserAgentPreferences>({
    preferred_language: 'en',
    weekly_digest_enabled: true,
    digest_in_app_enabled: true,
    digest_email_enabled: false,
  });
  const [nbaRefreshTick, setNbaRefreshTick] = useState(0);
  const [sensorStatus, setSensorStatus] = useState<TamperSensorStatus | null>(null);
  const sensorVerifyingRef = useRef(false);
  const lastTamperEventRef = useRef<string | null>(null);
  const [resaleState, setResaleState] = useState<{
    deviceId: string;
    data: ResaleSummaryResponse | null;
    error: string | null;
  } | null>(null);
  const [resaleLoading, setResaleLoading] = useState(false);

  const loadData = useCallback(async (preferredDeviceId?: string, redirectToDashboard = false) => {
    if (!isSupabaseConfigured) {
      setConnectionError('Supabase environment variables (VITE_SUPABASE_URL / VITE_SUPABASE_ANON_KEY) are not configured.');
      setLoading(false);
      return;
    }

    setRefreshing(true);
    setConnectionError(null);

    try {
      const { data: sessionData, error: sessErr } = await supabase.auth.getSession();
      if (sessErr) throw new Error(sessErr.message || 'Authentication check failed.');

      const session = sessionData?.session;
      setAccessToken(session?.access_token ?? null);

      let loadedProfile: UserProfile | null = null;
      if (session?.user) {
        const { data: prof } = await supabase
          .from('user_profiles')
          .select('*')
          .eq('id', session.user.id)
          .limit(1)
          .maybeSingle();

        const meta = (session.user.user_metadata || {}) as Record<string, unknown>;
        const baseProf = prof
          ? (prof as UserProfile)
          : {
              id: session.user.id,
              email: session.user.email || '',
              role: ((meta.role as UserProfile['role']) || 'owner'),
              created_at: session.user.created_at,
            };

        loadedProfile = {
          ...baseProf,
          full_name: baseProf.full_name || (typeof meta.full_name === 'string' ? meta.full_name : null),
          user_code: baseProf.user_code || (typeof meta.user_code === 'string' ? meta.user_code : null),
          phone: baseProf.phone || (typeof meta.phone === 'string' ? meta.phone : null),
          locality: baseProf.locality || (typeof meta.locality === 'string' ? meta.locality : null),
        };

        if (session.access_token) {
          fetch(`${AGENT_API_URL}/agents/preferences`, {
            headers: { Authorization: `Bearer ${session.access_token}` },
            signal: AbortSignal.timeout(4000),
          })
            .then((r) => (r.ok ? r.json() : null))
            .then((p) => {
              if (p?.ok && p.preferences) {
                setAgentPrefs(p.preferences as UserAgentPreferences);
              }
            })
            .catch(() => null);
        }
      }
      setProfile(loadedProfile);

      if (!session?.user) {
        // Signed out -> first-time Welcome screen (Auto-Detect Device)
        setDevices([]);
        setOwnersById({});
        setSelectedDeviceId(null);
        setScans([]);
        setLatestScore(null);
        setTamperEvents([]);
        setLifecycleEvents([]);
        setPendingTransfer(null);
        setRegRequests([]);
        setLoading(false);
        setRefreshing(false);
        return;
      }

      let list: Device[] = [];
      let nextOwnersById: Record<string, DeviceOwnerInfo> = {};

      if (canRegisterDevice(loadedProfile?.role) && session.access_token) {
        try {
          const mfgRes = await fetch(`${AGENT_API_URL}/manufacturer/devices`, {
            headers: { Authorization: `Bearer ${session.access_token}` },
            signal: AbortSignal.timeout(8000),
          });
          const mfgJson = await mfgRes.json().catch(() => null);
          if (mfgRes.ok && mfgJson?.ok && Array.isArray(mfgJson.devices)) {
            list = mfgJson.devices as Device[];
            nextOwnersById = (mfgJson.owners_by_id || {}) as Record<string, DeviceOwnerInfo>;
          }
        } catch {
          // Local agent offline; fall back to direct Supabase query below
        }
      }

      const isOwnerOrBuyer = !loadedProfile?.role || loadedProfile.role === 'owner' || loadedProfile.role === 'buyer';

      if (list.length === 0) {
        let devQuery = supabase
          .from('device')
          .select('*')
          .order('created_at', { ascending: false });

        if (isOwnerOrBuyer) {
          devQuery = devQuery.eq('owner_id', session.user.id);
        }

        const { data: devRows, error: devErr } = await devQuery.limit(
          canRegisterDevice(loadedProfile?.role) ? 1000 : isOwnerOrBuyer ? 10 : 50
        );

        if (devErr) {
          throw new Error(devErr.message || 'Unable to query devices from Supabase.');
        }
        list = (devRows || []) as Device[];

        if (canRegisterDevice(loadedProfile?.role)) {
          const ownerIds = Array.from(new Set(list.map((d) => d.owner_id).filter(Boolean))) as string[];
          if (ownerIds.length > 0) {
            const { data: ownerProfiles } = await supabase
              .from('user_profiles')
              .select('id,email,full_name,phone,locality,user_code,role')
              .in('id', ownerIds);
            for (const op of (ownerProfiles || []) as DeviceOwnerInfo[]) {
              nextOwnersById[op.id] = op;
            }
          }
        }
      }

      setDevices(list);
      setOwnersById(nextOwnersById);

      const ownedDevice = list.find((d) => d.owner_id === session.user.id);
      const targetId =
        preferredDeviceId && list.some((d) => d.device_id === preferredDeviceId)
          ? preferredDeviceId
          : selectedDeviceId && list.some((d) => d.device_id === selectedDeviceId)
            ? selectedDeviceId
            : ownedDevice?.device_id ?? list[0]?.device_id ?? null;

      setSelectedDeviceId(targetId);

      if (canRegisterDevice(loadedProfile?.role)) {
        const { data: reqData } = await supabase
          .from('registration_requests')
          .select('*')
          .order('created_at', { ascending: false })
          .limit(30);
        setRegRequests((reqData || []) as RegistrationRequest[]);
      } else {
        setRegRequests([]);
      }

      if (targetId) {
        const [scRes, tsRes, tmRes, lcRes, trRes] = await Promise.all([
          supabase.from('scans').select('*').eq('device_id', targetId).order('created_at', { ascending: false }).limit(20),
          supabase.from('trust_scores').select('*').eq('device_id', targetId).order('created_at', { ascending: false }).limit(1),
          supabase.from('tamper_events').select('*').eq('device_id', targetId).order('detected_at', { ascending: false }).limit(20),
          supabase.from('lifecycle_events').select('*').eq('device_id', targetId).order('created_at', { ascending: false }).limit(50),
          supabase.from('ownership_transfers').select('*').eq('device_id', targetId).eq('status', 'pending').order('created_at', { ascending: false }).limit(1),
        ]);

        setScans((scRes.data || []) as Scan[]);
        setLatestScore((tsRes.data?.[0] || null) as TrustScore | null);
        setTamperEvents((tmRes.data || []) as TamperEvent[]);
        setLifecycleEvents((lcRes.data || []) as LifecycleEvent[]);
        setPendingTransfer((trRes.data?.[0] || null) as OwnershipTransfer | null);

        // Auto-navigate to main dashboard after sign-in/claim or when leaving welcome
        setActiveNav((prev) => {
          if (redirectToDashboard || prev === 'welcome') {
            if (preferredDeviceId) return 'overview';
            return loadedProfile?.role === 'manufacturer' ? 'manufacturer' : 'overview';
          }
          return prev;
        });
      } else {
        setScans([]);
        setLatestScore(null);
        setTamperEvents([]);
        setLifecycleEvents([]);
        setPendingTransfer(null);

        if (canRegisterDevice(loadedProfile?.role)) {
          setActiveNav((prev) => (redirectToDashboard || prev !== 'account' ? 'manufacturer' : 'account'));
        } else {
          setActiveNav((prev) => (redirectToDashboard || prev !== 'account' ? 'scans' : 'account'));
        }
      }
    } catch (err: unknown) {
      const msg = err instanceof Error && err.message ? err.message : 'Unable to connect to Supabase.';
      setConnectionError(msg);
      try {
        const hwRes = await fetch(`${AGENT_API_URL}/hardware`, { signal: AbortSignal.timeout(25000) });
        if (hwRes.ok) {
          const hwJson = await hwRes.json();
          if (hwJson.ok && hwJson.snapshot) {
            setLocalLiveSnap(hwJson.snapshot as HardwareSnapshot);
          }
        }
      } catch {
        // Local agent not running
      }
    } finally {
      setLoading(false);
      setRefreshing(false);
      setNbaRefreshTick((t) => t + 1);
    }
  }, [selectedDeviceId]);

  useEffect(() => {
    if (publicPreviewId) return;
    const timer = window.setTimeout(() => {
      void loadData();
    }, 0);
    return () => window.clearTimeout(timer);
  }, [loadData, publicPreviewId]);

  useEffect(() => {
    let active = true;
    fetch(`${AGENT_API_URL}/capabilities`, { signal: AbortSignal.timeout(4000) })
      .then((res) => (res.ok ? res.json() : null))
      .then((data) => {
        if (active && data?.ok) {
          setNemotronCaps(data as NemotronCapabilities);
        }
      })
      .catch(() => {
        if (active) setNemotronCaps(null);
      });
    return () => {
      active = false;
    };
  }, []);

  const device = devices.find((d) => d.device_id === selectedDeviceId) || devices[0] || null;
  const resaleSummary =
    device && resaleState && resaleState.deviceId === device.device_id ? resaleState.data : null;
  const resaleError =
    device && resaleState && resaleState.deviceId === device.device_id ? resaleState.error : null;
  const latestScan = scans[0];
  const hw: HardwareSnapshot = useMemo(
    () => latestScan?.snapshot || device?.original_hardware || device?.baseline_snapshot || {},
    [latestScan, device]
  );

  const triggerScan = useCallback(async () => {
    if (scanning) return;
    setScanning(true);
    setScanStatus('Collecting live hardware snapshot…');

    try {
      let ok = false;
      let errText = '';
      let validatedCount = 0;
      let mismatchCount = 0;
      try {
        const res = await fetch(`${AGENT_API_URL}/scan`, {
          method: 'POST',
          headers: {
            'Content-Type': 'application/json',
            ...(accessToken ? { Authorization: `Bearer ${accessToken}` } : {}),
          },
          body: JSON.stringify({
            scan_type: 'verification',
            ...(device ? { device_id: device.device_id } : {}),
          }),
          signal: AbortSignal.timeout(35000),
        });
        const body = await res.json().catch(() => ({}));
        if (res.ok && body.ok) {
          ok = true;
          const pendingRepairs = lifecycleEvents.filter(
            (ev) =>
              ev.verification_status === 'verification_pending' &&
              ['repair', 'hardware_upgrade', 'component_replacement'].includes(ev.event_type)
          );
          for (const ev of pendingRepairs) {
            const vRes = await fetch(`${AGENT_API_URL}/verify-update`, {
              method: 'POST',
              headers: {
                'Content-Type': 'application/json',
                ...(accessToken ? { Authorization: `Bearer ${accessToken}` } : {}),
              },
              body: JSON.stringify({ lifecycle_event_id: ev.id, run_fresh_scan: false }),
              signal: AbortSignal.timeout(15000),
            }).catch(() => null);
            const vBody = vRes ? await vRes.json().catch(() => null) : null;
            if (vBody?.ok) {
              if (vBody.matched) validatedCount += 1;
              else if (vBody.validation_outcome === 'mismatch') mismatchCount += 1;
            }
          }
        } else {
          errText = body.error || `Agent returned HTTP ${res.status}`;
        }
      } catch (e2) {
        errText = e2 instanceof Error ? e2.message : 'Local agent unreachable';
      }

      if (ok) {
        const suffix =
          validatedCount > 0
            ? ` · ${validatedCount} repair record(s) validated`
            : mismatchCount > 0
              ? ` · ${mismatchCount} repair mismatch flagged`
              : '';
        setScanStatus(`Hardware scan verified${suffix}`);
      } else {
        setScanStatus(`Scan failed: ${errText}`);
      }
      await loadData();
    } finally {
      setScanning(false);
      setTimeout(() => setScanStatus(null), 5000);
    }
  }, [scanning, accessToken, device, lifecycleEvents, loadData]);

  const embeddedPublicPassport: PublicPassport | null = useMemo(() => {
    if (!device) return null;
    return {
      device: {
        device_id: device.device_id,
        nickname: device.nickname,
        manufacturer_name: device.manufacturer_name,
        brand: device.brand,
        model_name: device.model_name,
        manufacturing_date: device.manufacturing_date,
        manufacturing_location: device.manufacturing_location,
        warranty_months: device.warranty_months,
        warranty_expiry: device.warranty_expiry,
        warranty_terms: device.warranty_terms,
        verification_status: device.verification_status,
        lifecycle_stage: device.lifecycle_stage,
        is_claimed: Boolean(device.owner_id),
        has_pending_transfer: Boolean(pendingTransfer),
        created_at: device.created_at,
        last_scan_at: device.last_scan_at,
      },
      original_hardware: device.original_hardware || device.baseline_snapshot,
      hardware: hw,
      latest_flags: latestScan?.flags || [],
      trust_score: latestScore
        ? {
            score: latestScore.score,
            health_score: latestScore.health_score,
            breakdown: latestScore.breakdown,
            rul_months: latestScore.rul_months,
            analysis: latestScore.analysis,
            created_at: latestScore.created_at,
          }
        : null,
      lifecycle_events: lifecycleEvents.map(({ performed_by: _p, actor_email: _e, id: _id, device_id: _did, ...rest }) => rest),
      scan_history: scans.map((s) => ({
        scan_type: s.scan_type,
        flag_count: s.flags?.length || 0,
        flags: s.flags || [],
        created_at: s.created_at,
      })),
    };
  }, [device, hw, latestScan, latestScore, lifecycleEvents, pendingTransfer, scans]);

  useEffect(() => {
    if (publicPreviewId || !accessToken || !device?.device_id) return;
    let active = true;

    const pollSensor = async () => {
      try {
        const res = await fetch(`${AGENT_API_URL}/tamper/sensor/status`, {
          headers: { Authorization: `Bearer ${accessToken}` },
          signal: AbortSignal.timeout(5000),
        });
        const body = (await res.json().catch(() => null)) as TamperSensorStatus | null;
        if (!active || !res.ok || !body?.ok) return;
        setSensorStatus(body);

        const nowVerifying = Boolean(body.verification_in_progress);
        const currAlertId = body.latest_alert?.event_id ?? null;
        if (
          (sensorVerifyingRef.current && !nowVerifying) ||
          (currAlertId && currAlertId !== lastTamperEventRef.current)
        ) {
          lastTamperEventRef.current = currAlertId;
          void loadData(device.device_id);
        }
        sensorVerifyingRef.current = nowVerifying;
      } catch {
        // Local agent offline
      }
    };

    const initTimer = window.setTimeout(() => {
      void pollSensor();
    }, 0);
    const interval = window.setInterval(() => {
      void pollSensor();
    }, 1500);

    return () => {
      active = false;
      window.clearTimeout(initTimer);
      window.clearInterval(interval);
    };
  }, [publicPreviewId, accessToken, device?.device_id, loadData]);

  if (publicPreviewId) {
    return (
      <PublicPassportView
        deviceId={publicPreviewId}
        embeddedPassport={!passportQueryId && device?.device_id === publicPreviewId ? embeddedPublicPassport : null}
        onExitPublicView={() => {
          setPublicPreviewId(null);
          if (typeof window !== 'undefined' && window.location.search.includes('passport=')) {
            const cleanUrl = new URL(window.location.href);
            cleanUrl.searchParams.delete('passport');
            window.history.replaceState({}, '', cleanUrl.toString());
            void loadData();
          }
        }}
      />
    );
  }

  const latestFlags: Flag[] = latestScan?.flags || [];
  const ram = hw.ram?.[0];
  const diskEntry = hw.disks?.[0];
  const allGpus = hw.gpus && hw.gpus.length > 0 ? hw.gpus : hw.gpu ? [hw.gpu] : [];
  const primaryGpu = allGpus.find((g) => g.type === 'discrete') || allGpus[0];
  const vMeta = verificationStatusMeta(device?.verification_status);
  const estHealth = latestScore?.health_score ?? latestScore?.analysis?.health_score ?? null;
  const allowScan = canRunScan(profile?.role);
  const isManufacturer = canRegisterDevice(profile?.role);

  const navItems: Array<{ id: NavTab; icon: React.ReactNode; tip: string; visible: boolean }> = [
    { id: 'welcome', icon: <Search size={19} />, tip: 'Auto-Detect & Device Access', visible: !profile },
    { id: 'scans', icon: <Zap size={19} />, tip: 'Scan & Verify Hardware', visible: Boolean(profile) },
    { id: 'manufacturer', icon: <Factory size={19} />, tip: 'Manufacturer Portal', visible: isManufacturer },
    { id: 'overview', icon: <Home size={19} />, tip: 'Device Overview', visible: Boolean(device) },
    { id: 'hardware', icon: <Cpu size={19} />, tip: 'Hardware Inventory', visible: Boolean(device) },
    { id: 'passport', icon: <QrCode size={19} />, tip: 'QR Passport', visible: Boolean(device) },
    { id: 'lifecycle', icon: <History size={19} />, tip: 'Lifecycle & Transfers', visible: Boolean(device) },
    { id: 'account', icon: <UserCheck size={19} />, tip: profile ? 'Account & Profile' : 'Manufacturer / Partner Sign In', visible: true },
  ];

  return (
    <div className="app-container">
      {/* ── SIDEBAR ── */}
      <nav className="sidebar" aria-label="Main navigation">
        <div className="sidebar-logo" title="ProductDNA – Intelligent Digital Product Passport">
          <Shield size={20} />
        </div>
        <div className="sidebar-divider" />
        {navItems
          .filter((item) => item.visible)
          .map((item) => (
            <button
              key={item.id}
              type="button"
              className={`sidebar-icon ${activeNav === item.id ? 'active' : ''}`}
              onClick={() => setActiveNav(item.id)}
              title={item.tip}
            >
              {item.icon}
            </button>
          ))}
      </nav>

      {/* ── MAIN WORKSPACE ── */}
      <main className="main-area">
        <header className="header">
          <div className="header-left">
            <div className="header-eyebrow">
              <span className={`dot ${connectionError ? 'dot-red' : scanning ? 'dot-pulse' : 'dot-green'}`} />
              <span>
                {connectionError
                  ? 'Database Disconnected'
                  : scanning
                    ? 'Scanning Hardware…'
                    : 'ProductDNA – Intelligent Digital Product Passport'}
              </span>
            </div>
            <h1 className="header-title">
              {activeNav === 'welcome' && 'Register or Lookup Device'}
              {activeNav === 'manufacturer' && 'Manufacturer Factory Portal'}
              {activeNav === 'overview' && 'Device Overview & Verification'}
              {activeNav === 'hardware' && 'Hardware Inventory'}
              {activeNav === 'passport' && 'Digital Product Passport & QR'}
              {activeNav === 'lifecycle' && 'Lifecycle, Transfers & Verification'}
              {activeNav === 'scans' && 'Diagnostic Scans & Tamper Detection'}
              {activeNav === 'account' && 'Account & Role Permissions'}
            </h1>
          </div>

          <div className="header-right">
            {scanStatus && (
              <div className="scan-toast-pill">
                <Sparkles size={12} />
                <span>{scanStatus}</span>
              </div>
            )}

            {devices.length > 1 && profile?.role !== 'owner' && profile?.role !== 'buyer' && (
              <select
                className="device-select"
                value={device?.device_id || ''}
                onChange={(e) => {
                  setSelectedDeviceId(e.target.value);
                  void loadData(e.target.value);
                }}
              >
                {devices.map((d) => (
                  <option key={d.device_id} value={d.device_id}>
                    {d.brand || ''} {d.model_name || d.nickname} ({d.device_id.slice(0, 12)})
                  </option>
                ))}
              </select>
            )}

            {device && (
              <div className="device-chip" title="ProductDNA Device ID">
                <Fingerprint size={13} />
                <span className="device-chip-id">{device.device_id}</span>
              </div>
            )}

            <button type="button" className="device-chip" onClick={() => setActiveNav('account')}>
              <UserCheck size={13} />
              <span style={{ fontSize: 11 }}>{profile ? ROLE_LABELS[profile.role] : 'Sign In'}</span>
            </button>

            {device && allowScan && (
              <button
                type="button"
                className={`quick-scan-btn ${scanning ? 'scanning' : ''}`}
                onClick={triggerScan}
                disabled={scanning}
              >
                <Zap size={14} className={scanning ? 'spin' : ''} />
                <span>{scanning ? 'Scanning…' : 'Verify Hardware'}</span>
              </button>
            )}

            <button
              type="button"
              className={`refresh-btn ${refreshing ? 'spinning' : ''}`}
              onClick={() => loadData()}
              disabled={refreshing || scanning}
            >
              <RefreshCw size={14} />
              <span>Sync</span>
            </button>
          </div>
        </header>

        {loading && (
          <div className="card">
            <div className="placeholder-center">Loading ProductDNA…</div>
          </div>
        )}

        {/* Live Physical Magnet-Loss & Reconnect Hardware Scan Banner (top of dashboard) */}
        {!loading &&
          device &&
          sensorStatus &&
          (!sensorStatus.device_id || sensorStatus.device_id === device.device_id) &&
          (sensorStatus.enclosure_state === 'tampered' ||
            sensorStatus.verification_in_progress ||
            Boolean(sensorStatus.latest_alert)) && (
            <div
              className={`alert-banner ${
                sensorStatus.enclosure_state === 'tampered' ||
                sensorStatus.verification_in_progress ||
                sensorStatus.latest_alert?.verification_outcome === 'tampering_detected_changes_found'
                  ? 'alert-err'
                  : 'alert-ok'
              }`}
              style={{ marginBottom: 16, justifyContent: 'space-between', flexWrap: 'wrap' }}
            >
              <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
                <ShieldAlert size={18} />
                <div>
                  <div style={{ fontWeight: 700 }}>
                    {sensorStatus.enclosure_state === 'tampered'
                      ? 'Physical Tampering Detected — Magnet Connection Lost'
                      : sensorStatus.verification_in_progress
                        ? 'Magnet Reconnected — Running Full Hardware Scan…'
                        : 'Hardware Scan Complete After Tamper Event'}
                  </div>
                  <div style={{ fontSize: 12 }}>
                    {sensorStatus.enclosure_state === 'tampered'
                      ? 'The enclosure was opened (magnet separated). Reconnect the magnet to automatically scan all hardware and detect changes.'
                      : sensorStatus.verification_in_progress
                        ? 'Scanning CPU, RAM, Storage, GPU, Motherboard, BIOS, Battery, and Security against baseline…'
                        : sensorStatus.latest_alert?.verification_outcome === 'tampering_detected_changes_found'
                          ? `Tampering Detected – Hardware Changes Found: ${sensorStatus.latest_alert.changed_components.join(', ') || 'components modified'}.`
                          : sensorStatus.latest_alert?.verification_outcome === 'tampering_detected_no_changes'
                            ? 'Tampering Detected – Full hardware scan completed with no hardware changes found.'
                            : sensorStatus.latest_alert?.verification_outcome === 'hardware_verification_failed'
                              ? 'Hardware Verification Failed (tamper event retained).'
                              : 'Magnet connection lost on ESP-12E reed sensor (enclosure opened).'}
                  </div>
                </div>
              </div>
              <button
                type="button"
                className="btn-secondary"
                onClick={() => setActiveNav('scans')}
              >
                View Tamper & Verification Report
              </button>
            </div>
          )}

        {/* Disconnected State */}
        {!loading && connectionError && activeNav !== 'account' && (
          <div className="dash">
            <div className="card">
              <div className="empty-hero" style={{ padding: '36px 20px' }}>
                <div className="empty-icon"><WifiOff size={36} /></div>
                <h2>Database Disconnected</h2>
                <p>{connectionError}</p>
                <div className="code-box">
                  1. Verify <code>web/.env</code> and <code>diagnostic_agent/.env</code> Supabase credentials
                  <br />
                  2. Run <code>supabase/schema.sql</code> in the Supabase SQL Editor
                  <br />
                  3. Run <code>python diagnostic_agent/api_server.py</code> for local hardware scanning
                </div>
                <button type="button" className="btn-primary" style={{ marginTop: 18 }} onClick={() => loadData()}>
                  <RefreshCw size={14} /> Retry Connection
                </button>
              </div>
            </div>

            {localLiveSnap && (
              <div className="card">
                <div className="section-header">
                  <span className="section-icon"><Cpu size={16} /></span>
                  <span>Live Local Hardware Preview (From Local Agent)</span>
                </div>
                <HardwareInventory hw={localLiveSnap} />
              </div>
            )}
          </div>
        )}

        {/* Account Tab */}
        {!loading && activeNav === 'account' && (
          <AuthPanel
            profile={profile}
            accessToken={accessToken}
            selectedDeviceId={device?.device_id || null}
            preferences={agentPrefs}
            onPreferencesUpdated={(prefs) => setAgentPrefs(prefs)}
            onGoToAutoDetect={() => setActiveNav('welcome')}
            onAuthChange={async (linkedDeviceId, redirectToDashboard) => {
              await loadData(linkedDeviceId, Boolean(redirectToDashboard));
              if (!redirectToDashboard && !linkedDeviceId) {
                setActiveNav('welcome');
              }
            }}
          />
        )}

        {/* Welcome / Auto-Detect / Owner Onboarding Tab */}
        {!loading && !connectionError && activeNav === 'welcome' && (
          <WelcomeScreen
            profile={profile}
            onOpenAuth={() => setActiveNav('account')}
            onOpenPublicPassport={(id) => setPublicPreviewId(id)}
            onDeviceAuthSuccess={async (id) => {
              await loadData(id, true);
            }}
          />
        )}

        {/* Manufacturer Dashboard Tab */}
        {!loading && !connectionError && activeNav === 'manufacturer' && profile && isManufacturer && (
          <ManufacturerDashboard
            profile={profile}
            devices={devices}
            ownersById={ownersById}
            requests={regRequests}
            accessToken={accessToken}
            nemotronEnabled={Boolean(nemotronCaps?.features?.triage)}
            onRefresh={() => loadData()}
            onSelectDevice={(id) => {
              setSelectedDeviceId(id);
              void loadData(id);
              setActiveNav('overview');
            }}
            onOpenPublicPassport={(id) => setPublicPreviewId(id)}
          />
        )}

        {/* Device Overview & Tabs (only when a device is linked/selected) */}
        {!loading && !connectionError && device && activeNav === 'overview' && (
          <div className="dash">
            <NextBestActionCard
              deviceId={device.device_id}
              accessToken={accessToken}
              language={agentPrefs.preferred_language}
              refreshTrigger={nbaRefreshTick}
              onExecuteAction={(target) => {
                if (target === 'verify_hardware') {
                  void triggerScan();
                } else if (['lifecycle', 'scans', 'hardware', 'overview', 'passport', 'account'].includes(target)) {
                  setActiveNav(target as NavTab);
                }
              }}
            />

            <div className="dash-row">
              <div className="card card-identity">
                <div className="card-hdr" style={{ justifyContent: 'space-between' }}>
                  <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                    <CircuitBoard size={15} />
                    <span>Device Identity</span>
                  </div>
                  <Badge text={vMeta.label} type={vMeta.badgeType} />
                </div>

                <div className="identity-name">
                  {device.brand || ''} {device.model_name || device.nickname}
                </div>
                <div className="identity-model">
                  {device.manufacturer_name || hw.motherboard?.system_manufacturer || '—'} · Stage: {device.lifecycle_stage || 'active'}
                </div>

                <div className="identity-rows">
                  <div className="identity-row">
                    <span>Serial Number</span>
                    <span className="mono-val">{device.serial_number || hw.motherboard?.serial || '—'}</span>
                  </div>
                  <div className="identity-row">
                    <span>Manufactured</span>
                    <span>
                      {device.manufacturing_date || '—'}
                      {device.manufacturing_location ? ` · ${device.manufacturing_location}` : ''}
                    </span>
                  </div>
                  <div className="identity-row">
                    <span>Warranty</span>
                    <span>
                      {device.warranty_months ? `${device.warranty_months} mos` : '—'}
                      {device.warranty_expiry ? ` (until ${device.warranty_expiry})` : ''}
                    </span>
                  </div>
                  <div className="identity-row">
                    <span>BIOS Version</span>
                    <span className="mono-val">{hw.bios?.version || '—'}</span>
                  </div>
                  <div className="identity-row">
                    <span>TPM / Secure Boot</span>
                    <span>
                      {hw.security?.tpm_present ? `TPM ${hw.security.tpm_version || '2.0'}` : 'TPM —'} ·{' '}
                      {hw.security?.secure_boot_enabled ? 'Secure Boot On' : 'Secure Boot Off'}
                    </span>
                  </div>
                </div>
              </div>

              <div className="card card-score">
                <div className="card-hdr">
                  <ShieldCheck size={15} />
                  <span>Trust & Health Status</span>
                </div>

                {latestScore ? (
                  <div className="score-center">
                    <div className="dual-gauges">
                      <ArcGauge value={latestScore.score} label="Trust" size={126} sub={`${scoreGrade(latestScore.score)} (Measured)`} />
                      {estHealth != null && <ArcGauge value={estHealth} label="Health" size={126} sub="Estimated" />}
                    </div>

                    <div className="score-meta">
                      <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap', justifyContent: 'center' }}>
                        <Badge
                          text={latestScore.analysis?.health_status || scoreGrade(latestScore.score)}
                          type={latestScore.score >= 85 ? 'success' : latestScore.score >= 65 ? 'warning' : 'danger'}
                        />
                        {latestScore.rul_months != null && (
                          <div className="rul-chip">
                            <Clock size={12} />
                            <span>~{latestScore.rul_months} mos RUL (Est.)</span>
                          </div>
                        )}
                      </div>
                    </div>

                    {latestScore.analysis?.summary && (
                      <p className="score-summary">{latestScore.analysis.summary}</p>
                    )}
                  </div>
                ) : (
                  <div className="placeholder-center">Click Verify Hardware to compare this PC with its OEM baseline.</div>
                )}
              </div>

              <div className="card card-battery">
                <div className="card-hdr" style={{ justifyContent: 'space-between' }}>
                  <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                    {hw.battery?.plugged ? <BatteryCharging size={15} className="color-success" /> : <Battery size={15} />}
                    <span>Battery Status</span>
                  </div>
                  {hw.battery?.available && (
                    <Badge text={hw.battery.plugged ? 'AC Connected' : 'On Battery'} type={hw.battery.plugged ? 'success' : 'warning'} />
                  )}
                </div>

                {hw.battery?.available ? (
                  <div className="battery-body">
                    <div className="battery-gauges">
                      <ArcGauge value={hw.battery.percent ?? 0} label="Charge" size={110} unit="%" sub={hw.battery.time_remaining_str || hw.battery.status} />
                      {hw.battery.health_pct != null && (
                        <ArcGauge value={hw.battery.health_pct} label="Health" size={110} unit="%" sub="Measured" />
                      )}
                    </div>
                    <div className="battery-stats">
                      <div className="stat-item">
                        <span className="stat-label">Cycle Count</span>
                        <span className="stat-value">{hw.battery.cycle_count ?? '—'}</span>
                      </div>
                      <div className="stat-item">
                        <span className="stat-label">Chemistry</span>
                        <span className="stat-value">{hw.battery.chemistry || '—'}</span>
                      </div>
                    </div>
                  </div>
                ) : (
                  <div className="placeholder-center">
                    <Monitor size={28} style={{ opacity: 0.35 }} />
                    <span>No Battery Detected</span>
                  </div>
                )}
              </div>
            </div>

            <div className="dash-row">
              <div className="card card-metric">
                <div className="card-hdr" style={{ justifyContent: 'space-between' }}>
                  <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}><Cpu size={15} /><span>Processor</span></div>
                  {hw.cpu?.physical_cores && <Badge text={`${hw.cpu.physical_cores}C / ${hw.cpu.logical_cores ?? '?'}T`} type="info" />}
                </div>
                <div className="metric-title-lead">{hw.cpu?.model || '—'}</div>
                <div className="metric-big">{fmt(hw.cpu?.utilization_pct, '%', 0)}</div>
                <div className="metric-sub" style={{ marginBottom: 8 }}>Live Utilization</div>
                <ProgressBar value={hw.cpu?.utilization_pct ?? 0} color="var(--accent)" />
              </div>

              <div className="card card-metric">
                <div className="card-hdr" style={{ justifyContent: 'space-between' }}>
                  <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}><MemoryStick size={15} /><span>Memory (RAM)</span></div>
                  {ram?.summary?.slots_total != null && <Badge text={`${ram.summary.slots_used ?? '?'} / ${ram.summary.slots_total} Slots`} type="success" />}
                </div>
                <div className="metric-title-lead">
                  {ram?.summary?.installed_gb ? `${ram.summary.installed_gb} GB ` : ''}{ram?.modules?.[0]?.type || ''}
                </div>
                <div className="metric-big">{fmt(ram?.summary?.used_gb, ' GB')}</div>
                <div className="metric-sub" style={{ marginBottom: 8 }}>of {fmt(ram?.summary?.total_gb, ' GB')} usable</div>
                <ProgressBar value={ram?.summary?.percent ?? 0} color="var(--success)" />
              </div>

              <div className="card card-metric">
                <div className="card-hdr" style={{ justifyContent: 'space-between' }}>
                  <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}><Monitor size={15} /><span>Graphics</span></div>
                  <Badge text={`${allGpus.length} GPU${allGpus.length === 1 ? '' : 's'}`} type="purple" />
                </div>
                <div className="metric-title-lead">{primaryGpu?.name || '—'}</div>
                <div className="metric-sub">
                  VRAM: {primaryGpu?.vram_gb ? `${primaryGpu.vram_gb} GB` : 'Shared'} · Driver: {primaryGpu?.driver_version || '—'}
                </div>
              </div>

              <div className="card card-metric">
                <div className="card-hdr" style={{ justifyContent: 'space-between' }}>
                  <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}><HardDrive size={15} /><span>Storage</span></div>
                  {diskEntry?.smart_drives?.[0]?.health_status && <Badge text={`SMART: ${diskEntry.smart_drives[0].health_status}`} type="success" />}
                </div>
                <div className="metric-title-lead">{diskEntry?.physical_drives?.[0]?.model || '—'}</div>
                {diskEntry?.partitions?.[0] && (
                  <>
                    <div className="metric-sub" style={{ marginBottom: 8 }}>
                      {diskEntry.partitions[0].mountpoint} · {diskEntry.partitions[0].used_gb} / {diskEntry.partitions[0].total_gb} GB
                    </div>
                    <ProgressBar value={diskEntry.partitions[0].percent ?? 0} color="var(--accent)" />
                  </>
                )}
              </div>
            </div>

            <div className="dash-row">
              <div className="card card-flags">
                <div className="card-hdr" style={{ justifyContent: 'space-between' }}>
                  <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}><Activity size={15} /><span>Original vs Current Hardware Changes</span></div>
                  <span className="text-muted-sm">{latestFlags.length} flag(s)</span>
                </div>

                {latestFlags.length === 0 ? (
                  <div className="all-clean-box">
                    <CheckCircle2 size={22} style={{ color: 'var(--success)' }} />
                    <div>
                      <strong>Original Hardware Verified</strong>
                      <p>Scanned components match the manufacturer's original hardware profile.</p>
                    </div>
                  </div>
                ) : (
                  <div className="flags-list">
                    {latestFlags.map((f, i) => <FlagRow key={i} flag={f} />)}
                  </div>
                )}
              </div>

              <div className="card card-recs">
                <div className="card-hdr" style={{ justifyContent: 'space-between' }}>
                  <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}><Sparkles size={15} /><span>AI Maintenance & Consistency</span></div>
                  {latestScore?.analysis?.engine && <Badge text={latestScore.analysis.engine.includes('cloud') ? 'Cloud AI' : 'Local AI'} type="info" />}
                </div>

                {latestScore?.analysis?.consistency_analysis?.summary && (
                  <p className="text-muted-sm" style={{ marginBottom: 10 }}>{latestScore.analysis.consistency_analysis.summary}</p>
                )}

                {latestScore?.analysis?.maintenance_recommendations?.length ? (
                  <ul className="recs-list">
                    {latestScore.analysis.maintenance_recommendations.map((rec, i) => (
                      <li key={i} className="rec-item">
                        <CheckCircle2 size={13} style={{ color: 'var(--accent)', flexShrink: 0, marginTop: 2 }} />
                        <span>{rec}</span>
                      </li>
                    ))}
                  </ul>
                ) : (
                  <div className="all-clean-box small">
                    <CheckCircle2 size={18} style={{ color: 'var(--success)' }} />
                    <span>No predictive maintenance issues detected.</span>
                  </div>
                )}
              </div>
            </div>

            <WeeklyDigestCard
              deviceId={device.device_id}
              accessToken={accessToken}
              language={agentPrefs.preferred_language}
              compact
              onOpenSettings={() => setActiveNav('account')}
            />

            <PhysicalTamperSection
              deviceId={device.device_id}
              accessToken={accessToken}
              tamperEvents={tamperEvents}
              allowConfigure={allowScan}
              onRefresh={() => loadData(device.device_id)}
              onViewVerificationReport={() => setActiveNav('scans')}
            />
          </div>
        )}

        {!loading && !connectionError && device && activeNav === 'hardware' && <HardwareInventory hw={hw} />}

        {!loading && !connectionError && device && activeNav === 'passport' && (
          <div className="dash">
            <div className="card card-full no-print">
              <div className="section-header" style={{ justifyContent: 'space-between' }}>
                <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                  <span className="section-icon"><QrCode size={16} /></span>
                  <span>Digital Product Passport & Public QR Code</span>
                </div>
                {nemotronCaps?.features?.resale_summary &&
                  profile &&
                  ['owner', 'manufacturer', 'admin'].includes(profile.role as string) && (
                    <button
                      type="button"
                      className="btn-primary-sm"
                      disabled={resaleLoading}
                      onClick={async () => {
                        setResaleLoading(true);
                        setResaleState({ deviceId: device.device_id, data: null, error: null });
                        try {
                          const res = await fetch(
                            `${AGENT_API_URL}/passport/${encodeURIComponent(device.device_id)}/resale-summary`,
                            {
                              method: 'POST',
                              headers: {
                                ...(accessToken ? { Authorization: `Bearer ${accessToken}` } : {}),
                              },
                              signal: AbortSignal.timeout(25000),
                            }
                          );
                          const data = await res.json().catch(() => ({}));
                          if (!res.ok || !data.ok) {
                            throw new Error(data.error || 'Failed to generate resale certificate.');
                          }
                          setResaleState({
                            deviceId: device.device_id,
                            data: data as ResaleSummaryResponse,
                            error: null,
                          });
                        } catch (err: unknown) {
                          setResaleState({
                            deviceId: device.device_id,
                            data: null,
                            error: err instanceof Error ? err.message : 'Unable to generate resale certificate.',
                          });
                        } finally {
                          setResaleLoading(false);
                        }
                      }}
                    >
                      <Sparkles size={13} />
                      <span>{resaleLoading ? 'Generating Certificate…' : 'Generate Resale Certificate'}</span>
                    </button>
                  )}
              </div>
              <QrCodeCard deviceId={device.device_id} onOpenPublicView={() => setPublicPreviewId(device.device_id)} />
              {resaleError && (
                <div className="alert-banner alert-err" style={{ marginTop: 12 }}>
                  <span>{resaleError}</span>
                </div>
              )}
            </div>
            {resaleSummary && nemotronCaps?.features?.resale_summary && (
              <ResaleCertificate deviceId={device.device_id} data={resaleSummary} />
            )}
            {embeddedPublicPassport && (
              <div className="no-print">
                <PublicPassportView deviceId={device.device_id} embeddedPassport={embeddedPublicPassport} />
              </div>
            )}
          </div>
        )}

        {!loading && !connectionError && device && activeNav === 'lifecycle' && (
          <LifecyclePanel
            device={device}
            events={lifecycleEvents}
            pendingTransfer={pendingTransfer}
            profile={profile}
            accessToken={accessToken}
            nemotronEnabled={Boolean(nemotronCaps?.features?.document_extraction)}
            language={agentPrefs.preferred_language}
            onRefresh={() => loadData(device.device_id)}
          />
        )}

        {!loading && !connectionError && activeNav === 'scans' && (
          device ? (
            <ScansAndTamperPanel
              deviceId={device.device_id}
              scans={scans}
              tamperEvents={tamperEvents}
              profile={profile}
              accessToken={accessToken}
              scanning={scanning}
              onTriggerScan={triggerScan}
              onRefresh={() => loadData(device.device_id)}
              onViewVerificationReport={() => setActiveNav('overview')}
            />
          ) : (
            <WelcomeScreen
              profile={profile}
              onOpenAuth={() => setActiveNav('account')}
              onOpenPublicPassport={(id) => setPublicPreviewId(id)}
              onDeviceAuthSuccess={async (id) => {
                await loadData(id, true);
              }}
            />
          )
        )}
      </main>
    </div>
  );
}
