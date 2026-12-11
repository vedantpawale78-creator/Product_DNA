// src/components/WelcomeScreen.tsx
import { useEffect, useRef, useState } from 'react';
import {
  QrCode,
  Search,
  ShieldCheck,
  AlertTriangle,
  ExternalLink,
  CheckCircle2,
  UserCheck,
  Camera,
  X,
  Cpu,
  UserPlus,
  Lock,
} from 'lucide-react';
import {
  supabase,
  AGENT_API_URL,
  verificationStatusMeta,
  getErrorMessage,
} from '../lib/supabase';
import type { PublicPassport, UserProfile } from '../types';

interface Props {
  profile: UserProfile | null;
  onOpenAuth: () => void;
  onOpenPublicPassport: (deviceId: string) => void;
  onDeviceAuthSuccess: (deviceId?: string) => Promise<void>;
}

type DetectedDeviceSummary = {
  device_id: string;
  serial_number?: string | null;
  manufacturer_name?: string | null;
  brand?: string | null;
  model_name?: string | null;
  nickname?: string | null;
  manufacturing_date?: string | null;
  warranty_months?: number | null;
};

type DeviceAuthState =
  | { kind: 'idle' }
  | { kind: 'logging_in'; email: string; userCode?: string | null; deviceId: string }
  | { kind: 'needs_account'; device: DetectedDeviceSummary }
  | { kind: 'error'; message: string };

type LookupState =
  | { kind: 'idle' }
  | { kind: 'found'; deviceId: string; passport: PublicPassport }
  | { kind: 'not_found'; query: string }
  | { kind: 'error'; message: string };

function extractDeviceIdFromInput(raw: string): string {
  const trimmed = raw.trim();
  if (!trimmed) return '';
  try {
    const url = new URL(trimmed);
    const param = url.searchParams.get('passport');
    if (param) return param.trim();
  } catch {
    // Plain serial or Device ID
  }
  return trimmed;
}

export function WelcomeScreen({
  profile,
  onOpenAuth,
  onOpenPublicPassport,
  onDeviceAuthSuccess,
}: Props) {
  const [deviceAuth, setDeviceAuth] = useState<DeviceAuthState>({ kind: 'idle' });
  const [detecting, setDetecting] = useState(false);

  // Device-bound Owner Account Creation (only Name, Email, Phone, Locality — no password)
  const [ownerName, setOwnerName] = useState('');
  const [ownerEmail, setOwnerEmail] = useState('');
  const [ownerPhone, setOwnerPhone] = useState('');
  const [ownerLocality, setOwnerLocality] = useState('');
  const [creatingAccount, setCreatingAccount] = useState(false);

  // Public Passport Lookup (optional secondary lookup by Serial / QR)
  const [query, setQuery] = useState('');
  const [searching, setSearching] = useState(false);
  const [lookupState, setLookupState] = useState<LookupState>({ kind: 'idle' });
  const [actionMsg, setActionMsg] = useState<{ type: 'ok' | 'err'; text: string } | null>(null);

  const [cameraOpen, setCameraOpen] = useState(false);
  const [cameraError, setCameraError] = useState<string | null>(null);
  const videoRef = useRef<HTMLVideoElement | null>(null);

  const completeOtpLogin = async (tokenHash: string, deviceId?: string) => {
    const { error } = await supabase.auth.verifyOtp({
      token_hash: tokenHash,
      type: 'magiclink',
    });
    if (error) {
      throw error;
    }
    await onDeviceAuthSuccess(deviceId);
  };

  const handleAutoDetectDevice = async () => {
    setDetecting(true);
    setActionMsg(null);
    setDeviceAuth({ kind: 'idle' });

    try {
      const res = await fetch(`${AGENT_API_URL}/device-auth/detect`, {
        method: 'POST',
        signal: AbortSignal.timeout(30000),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok || !data.ok) {
        throw new Error(data.error || 'Could not detect this device.');
      }

      if (data.status === 'account_exists') {
        setDeviceAuth({
          kind: 'logging_in',
          email: data.email,
          userCode: data.user_code,
          deviceId: data.device_id,
        });
        await completeOtpLogin(data.token_hash, data.device_id);
        return;
      }

      if (data.status === 'needs_account') {
        setDeviceAuth({
          kind: 'needs_account',
          device: data.device as DetectedDeviceSummary,
        });
        return;
      }

      throw new Error('Unexpected response from local device agent.');
    } catch (err: unknown) {
      setDeviceAuth({
        kind: 'error',
        message: `${getErrorMessage(err, 'Auto-detect failed.')} (Run python diagnostic_agent/api_server.py on this device.)`,
      });
    } finally {
      setDetecting(false);
    }
  };

  const handleCreateOwnerAccount = async (e: React.FormEvent) => {
    e.preventDefault();
    if (deviceAuth.kind !== 'needs_account') return;

    setCreatingAccount(true);
    setActionMsg(null);
    try {
      const res = await fetch(`${AGENT_API_URL}/device-auth/register`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          name: ownerName.trim(),
          email: ownerEmail.trim(),
          phone: ownerPhone.trim(),
          locality: ownerLocality.trim(),
        }),
        signal: AbortSignal.timeout(30000),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok || !data.ok) {
        throw new Error(data.error || 'Failed to create owner account.');
      }

      setActionMsg({
        type: 'ok',
        text: `Account created (${data.user_code}) and linked to this device. Opening your dashboard…`,
      });
      await completeOtpLogin(data.token_hash, data.device_id);
    } catch (err: unknown) {
      setActionMsg({
        type: 'err',
        text: getErrorMessage(err, 'Could not create owner account.'),
      });
    } finally {
      setCreatingAccount(false);
    }
  };

  const performLookup = async (rawInput: string) => {
    const clean = extractDeviceIdFromInput(rawInput);
    if (!clean) return;
    setSearching(true);
    setActionMsg(null);
    try {
      const { data, error } = await supabase.rpc('lookup_device_public', { p_query: clean });
      if (error) throw error;
      if (!data || !data.found) {
        setLookupState({ kind: 'not_found', query: clean });
      } else {
        setLookupState({
          kind: 'found',
          deviceId: data.device_id,
          passport: data.passport as PublicPassport,
        });
      }
    } catch (err: unknown) {
      const msg = getErrorMessage(err, 'Lookup failed.');
      setLookupState({
        kind: 'error',
        message: msg.includes('lookup_device_public')
          ? 'Database schema not updated yet. Run supabase/schema.sql in your Supabase SQL Editor first.'
          : msg,
      });
    } finally {
      setSearching(false);
    }
  };

  useEffect(() => {
    if (!cameraOpen) return;
    let stream: MediaStream | null = null;
    let timer: number | undefined;
    let cancelled = false;

    const startCamera = async () => {
      try {
        if (!navigator.mediaDevices?.getUserMedia) {
          throw new Error('Camera access is not supported in this browser.');
        }
        stream = await navigator.mediaDevices.getUserMedia({ video: { facingMode: 'environment' } });
        if (cancelled) return;
        if (videoRef.current) {
          videoRef.current.srcObject = stream;
          await videoRef.current.play();
        }

        const BD = (
          window as unknown as {
            BarcodeDetector?: new (opts: { formats: string[] }) => {
              detect: (el: HTMLVideoElement) => Promise<Array<{ rawValue: string }>>;
            };
          }
        ).BarcodeDetector;
        if (!BD) {
          setCameraError('Live QR decoding is unavailable in this browser. Paste the QR link or Device ID below.');
          return;
        }
        const detector = new BD({ formats: ['qr_code'] });
        timer = window.setInterval(async () => {
          if (!videoRef.current || videoRef.current.readyState < 2) return;
          try {
            const codes = await detector.detect(videoRef.current);
            if (codes.length > 0 && codes[0].rawValue) {
              const val = extractDeviceIdFromInput(codes[0].rawValue);
              setQuery(val);
              setCameraOpen(false);
              void performLookup(val);
            }
          } catch {
            // Keep scanning
          }
        }, 450);
      } catch (err: unknown) {
        setCameraError(err instanceof Error ? err.message : 'Unable to start camera.');
      }
    };

    startCamera();

    return () => {
      cancelled = true;
      if (timer) window.clearInterval(timer);
      if (stream) {
        stream.getTracks().forEach((t) => t.stop());
      }
    };
  }, [cameraOpen]);

  return (
    <div className="welcome-wrap">
      {/* Primary Owner Device Auto-Detect Hero */}
      <div className="card welcome-hero-card">
        <div className="welcome-badge-row">
          <span className="badge badge-info">Device-Bound Owner Access</span>
          {profile && <span className="badge badge-success">Signed in: {profile.email}</span>}
        </div>
        <h2 className="welcome-title">Welcome to ProductDNA</h2>
        <p className="welcome-sub">
          Auto-detect this device to sign straight into your owner dashboard, or create your owner account if this is a new device.
        </p>

        <div className="form-actions" style={{ marginTop: 14, flexWrap: 'wrap' }}>
          {!profile && (
            <button
              type="button"
              className="btn-primary"
              onClick={handleAutoDetectDevice}
              disabled={detecting}
              style={{ padding: '11px 20px', fontSize: 14 }}
            >
              <Cpu size={16} />
              <span>{detecting ? 'Detecting This Device…' : 'Auto-Detect This Device'}</span>
            </button>
          )}
          {!profile && (
            <button type="button" className="btn-secondary" onClick={onOpenAuth}>
              <Lock size={14} />
              <span>Manufacturer / Partner Sign In</span>
            </button>
          )}
        </div>

        <p className="text-muted-sm" style={{ marginTop: 10 }}>
          No password required for device owners — access is verified directly from this physical device.
        </p>
      </div>

      {/* Auto-Detect Feedback / Outcomes */}
      {deviceAuth.kind === 'error' && (
        <div className="alert-banner alert-err">
          <AlertTriangle size={15} />
          <span>{deviceAuth.message}</span>
        </div>
      )}

      {deviceAuth.kind === 'logging_in' && (
        <div className="alert-banner alert-ok">
          <CheckCircle2 size={15} />
          <span>
            Verified device <strong>{deviceAuth.deviceId}</strong> — signing in to{' '}
            <strong>{deviceAuth.email}</strong>
            {deviceAuth.userCode ? ` (${deviceAuth.userCode})` : ''}…
          </span>
        </div>
      )}

      {/* No Owner Account Yet -> Create Owner Account */}
      {deviceAuth.kind === 'needs_account' && (
        <div className="card">
          <div className="section-header">
            <span className="section-icon"><UserPlus size={16} /></span>
            <span>Create Owner Account for This Device</span>
            <div className="section-header-action">
              <span className="badge badge-info">New Device</span>
            </div>
          </div>

          <div className="detail-grid" style={{ marginBottom: 16 }}>
            <div className="stat-item">
              <span className="stat-label">Manufacturer</span>
              <span className="stat-value">{deviceAuth.device.manufacturer_name || '—'}</span>
            </div>
            <div className="stat-item">
              <span className="stat-label">Brand & Model</span>
              <span className="stat-value">
                {deviceAuth.device.brand || ''} {deviceAuth.device.model_name || deviceAuth.device.nickname}
              </span>
            </div>
            <div className="stat-item">
              <span className="stat-label">ProductDNA ID</span>
              <span className="stat-value mono-val">{deviceAuth.device.device_id}</span>
            </div>
            <div className="stat-item">
              <span className="stat-label">Serial Number</span>
              <span className="stat-value mono-val">{deviceAuth.device.serial_number || '—'}</span>
            </div>
          </div>

          {actionMsg && (
            <div className={`alert-banner ${actionMsg.type === 'ok' ? 'alert-ok' : 'alert-err'}`} style={{ marginBottom: 12 }}>
              {actionMsg.type === 'ok' ? <CheckCircle2 size={15} /> : <AlertTriangle size={15} />}
              <span>{actionMsg.text}</span>
            </div>
          )}

          <form onSubmit={handleCreateOwnerAccount} className="form-stack">
            <p className="text-muted-sm">
              Enter your details below to register and link this device. A unique User ID is generated automatically — no password needed.
            </p>
            <div className="form-grid-2">
              <div className="form-field">
                <label>Full Name *</label>
                <input
                  type="text"
                  required
                  value={ownerName}
                  onChange={(e) => setOwnerName(e.target.value)}
                  placeholder="Your full name"
                />
              </div>
              <div className="form-field">
                <label>Email *</label>
                <input
                  type="email"
                  required
                  value={ownerEmail}
                  onChange={(e) => setOwnerEmail(e.target.value)}
                  placeholder="you@example.com"
                />
              </div>
              <div className="form-field">
                <label>Phone Number *</label>
                <input
                  type="tel"
                  required
                  value={ownerPhone}
                  onChange={(e) => setOwnerPhone(e.target.value)}
                  placeholder="+91 98765 43210"
                />
              </div>
              <div className="form-field">
                <label>Locality / City *</label>
                <input
                  type="text"
                  required
                  value={ownerLocality}
                  onChange={(e) => setOwnerLocality(e.target.value)}
                  placeholder="e.g., Pune, Maharashtra"
                />
              </div>
            </div>

            <button type="submit" className="btn-primary" disabled={creatingAccount} style={{ width: 'fit-content' }}>
              <UserCheck size={14} />
              <span>{creatingAccount ? 'Creating Account & Linking Device…' : 'Create Account & Open Dashboard'}</span>
            </button>
          </form>
        </div>
      )}

      {/* Secondary: Public QR / Serial Passport Lookup */}
      <div className="card">
        <div className="section-header">
          <span className="section-icon"><QrCode size={16} /></span>
          <span>Public Passport Lookup (Read-Only)</span>
        </div>
        <form
          className="welcome-search-row"
          style={{ marginTop: 0 }}
          onSubmit={(e) => {
            e.preventDefault();
            void performLookup(query);
          }}
        >
          <input
            type="text"
            className="welcome-input"
            placeholder="Enter Serial Number or ProductDNA ID (e.g., PDNA-...)"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
          />
          <button type="submit" className="btn-secondary" disabled={searching || !query.trim()}>
            <Search size={15} />
            <span>{searching ? 'Checking…' : 'Lookup Passport'}</span>
          </button>
          <button
            type="button"
            className="btn-secondary"
            onClick={() => {
              setCameraError(null);
              setCameraOpen((v) => !v);
            }}
          >
            <QrCode size={15} />
            <span>Scan QR</span>
          </button>
        </form>

        {cameraOpen && (
          <div className="qr-scanner-box" style={{ marginTop: 12 }}>
            <div className="qr-scanner-hdr">
              <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                <Camera size={15} />
                <span>Point camera at ProductDNA QR Code</span>
              </div>
              <button type="button" className="btn-secondary" onClick={() => setCameraOpen(false)}>
                <X size={13} /> Close
              </button>
            </div>
            {cameraError ? (
              <p className="text-muted-sm">{cameraError}</p>
            ) : (
              <video ref={videoRef} className="qr-video" muted playsInline />
            )}
          </div>
        )}
      </div>

      {lookupState.kind === 'error' && (
        <div className="alert-banner alert-err">
          <AlertTriangle size={15} />
          <span>{lookupState.message}</span>
        </div>
      )}

      {lookupState.kind === 'found' && (
        <div className="card">
          <div className="section-header">
            <span className="section-icon"><ShieldCheck size={16} /></span>
            <span>Public Device Passport</span>
            <div className="section-header-action">
              <span className={`badge badge-${verificationStatusMeta(lookupState.passport.device.verification_status).badgeType}`}>
                {verificationStatusMeta(lookupState.passport.device.verification_status).label}
              </span>
            </div>
          </div>

          <div className="detail-grid" style={{ marginBottom: 16 }}>
            <div className="stat-item">
              <span className="stat-label">Manufacturer</span>
              <span className="stat-value">{lookupState.passport.device.manufacturer_name || '—'}</span>
            </div>
            <div className="stat-item">
              <span className="stat-label">Brand & Model</span>
              <span className="stat-value">
                {lookupState.passport.device.brand || ''} {lookupState.passport.device.model_name || lookupState.passport.device.nickname}
              </span>
            </div>
            <div className="stat-item">
              <span className="stat-label">ProductDNA ID</span>
              <span className="stat-value mono-val">{lookupState.deviceId}</span>
            </div>
            <div className="stat-item">
              <span className="stat-label">Ownership Status</span>
              <span className="stat-value">
                {lookupState.passport.device.is_claimed ? 'Claimed by Owner' : 'Unclaimed (Factory Ready)'}
              </span>
            </div>
          </div>

          <button type="button" className="btn-secondary" onClick={() => onOpenPublicPassport(lookupState.deviceId)}>
            <ExternalLink size={14} /> View Full Public Passport
          </button>
        </div>
      )}

      {lookupState.kind === 'not_found' && (
        <div className="alert-banner alert-err">
          <AlertTriangle size={15} />
          <span>No registered passport found for <strong>{lookupState.query}</strong>.</span>
        </div>
      )}
    </div>
  );
}
