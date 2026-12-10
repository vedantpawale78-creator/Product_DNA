// src/components/WelcomeScreen.tsx
import { useEffect, useRef, useState } from 'react';
import {
  QrCode,
  Search,
  UserCheck,
  ShieldCheck,
  AlertTriangle,
  Camera,
  X,
  KeyRound,
  CheckCircle2,
  Send,
  ExternalLink,
  Cpu,
} from 'lucide-react';
import { supabase, AGENT_API_URL, verificationStatusMeta, getErrorMessage } from '../lib/supabase';
import type { PublicPassport, UserProfile } from '../types';

interface Props {
  profile: UserProfile | null;
  onOpenAuth: () => void;
  onOpenPublicPassport: (deviceId: string) => void;
  onDeviceClaimed: (deviceId: string) => Promise<void>;
}

function extractDeviceIdFromInput(raw: string): string {
  const trimmed = raw.trim();
  try {
    if (trimmed.includes('passport=')) {
      const url = new URL(trimmed.startsWith('http') ? trimmed : `https://example.com/${trimmed}`);
      const p = url.searchParams.get('passport');
      if (p) return p.trim();
    }
  } catch {
    // Not a URL; treat as raw serial or device ID
  }
  return trimmed;
}

export function WelcomeScreen({
  profile,
  onOpenAuth,
  onOpenPublicPassport,
  onDeviceClaimed,
}: Props) {
  const [query, setQuery] = useState('');
  const [searching, setSearching] = useState(false);
  const [detecting, setDetecting] = useState(false);
  const [lookupState, setLookupState] = useState<
    | { kind: 'idle' }
    | { kind: 'found'; deviceId: string; passport: PublicPassport }
    | { kind: 'not_found'; query: string }
    | { kind: 'error'; message: string }
  >({ kind: 'idle' });

  // QR Camera scanner state
  const [cameraOpen, setCameraOpen] = useState(false);
  const [cameraError, setCameraError] = useState<string | null>(null);
  const videoRef = useRef<HTMLVideoElement | null>(null);

  // Claim / Accept Transfer state
  const [claiming, setClaiming] = useState(false);
  const [actionMsg, setActionMsg] = useState<{ type: 'ok' | 'err'; text: string } | null>(null);

  // Unregistered device request state
  const [reqBrand, setReqBrand] = useState('');
  const [reqModel, setReqModel] = useState('');
  const [reqEmail, setReqEmail] = useState(profile?.email || '');
  const [reqNotes, setReqNotes] = useState('');
  const [reqSubmitted, setReqSubmitted] = useState(false);

  const performLookup = async (rawInput: string) => {
    const cleaned = extractDeviceIdFromInput(rawInput);
    if (!cleaned) return;
    setSearching(true);
    setActionMsg(null);
    setReqSubmitted(false);

    try {
      const { data, error } = await supabase.rpc('lookup_device_public', { p_query: cleaned });
      if (error) throw error;
      if (!data || !data.found) {
        setLookupState({ kind: 'not_found', query: cleaned });
      } else {
        setLookupState({
          kind: 'found',
          deviceId: data.device_id,
          passport: data.passport as PublicPassport,
        });
      }
    } catch (err: unknown) {
      const msg = getErrorMessage(err, 'Lookup failed. Check Supabase connection.');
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

  const handleAutoDetect = async () => {
    setDetecting(true);
    setActionMsg(null);
    try {
      const res = await fetch(`${AGENT_API_URL}/hardware`, { signal: AbortSignal.timeout(30000) });
      const data = await res.json();
      if (!res.ok || !data.ok) {
        throw new Error(data.error || 'Local agent unavailable.');
      }
      const detected = data.detected_serial || data.suggested_device_id;
      if (!detected) {
        throw new Error('Could not detect a unique hardware serial or Device ID.');
      }
      setQuery(detected);
      await performLookup(detected);
    } catch (err: unknown) {
      setLookupState({
        kind: 'error',
        message: `${getErrorMessage(err, 'Auto-detect failed.')} (Run python diagnostic_agent/api_server.py or enter Serial/Device ID manually.)`,
      });
    } finally {
      setDetecting(false);
    }
  };

  // Optional native BarcodeDetector QR camera scan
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

        const BD = (window as unknown as { BarcodeDetector?: new (opts: { formats: string[] }) => { detect: (el: HTMLVideoElement) => Promise<Array<{ rawValue: string }>> } }).BarcodeDetector;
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

  const handleClaim = async (e: React.FormEvent) => {
    e.preventDefault();
    if (lookupState.kind !== 'found') return;
    if (!profile) {
      onOpenAuth();
      return;
    }

    setClaiming(true);
    setActionMsg(null);
    try {
      const rpcName = lookupState.passport.device.has_pending_transfer
        ? 'accept_ownership_transfer'
        : 'claim_device';

      const params = { p_device_id: lookupState.deviceId };

      const { error } = await supabase.rpc(rpcName, params);
      if (error) throw error;

      setActionMsg({
        type: 'ok',
        text:
          rpcName === 'accept_ownership_transfer'
            ? 'Ownership transfer accepted! Opening your device dashboard…'
            : 'Device claimed and linked to your account!',
      });
      await onDeviceClaimed(lookupState.deviceId);
    } catch (err: unknown) {
      setActionMsg({
        type: 'err',
        text: getErrorMessage(err, 'Verification failed.'),
      });
    } finally {
      setClaiming(false);
    }
  };

  const handleRequestRegistration = async (e: React.FormEvent) => {
    e.preventDefault();
    if (lookupState.kind !== 'not_found') return;
    try {
      const { error } = await supabase.from('registration_requests').insert({
        serial_number: lookupState.query,
        brand: reqBrand.trim() || null,
        model_name: reqModel.trim() || null,
        requester_id: profile?.id || null,
        requester_email: (reqEmail || profile?.email || '').trim() || null,
        notes: reqNotes.trim() || null,
      });
      if (error) throw error;
      setReqSubmitted(true);
    } catch (err: unknown) {
      setActionMsg({
        type: 'err',
        text: getErrorMessage(err, 'Could not submit request.'),
      });
    }
  };

  return (
    <div className="welcome-wrap">
      <div className="card welcome-hero-card">
        <div className="welcome-badge-row">
          <span className="badge badge-info">Manufacturer-Verified Passport</span>
          {profile && <span className="badge badge-success">Signed in: {profile.email}</span>}
        </div>
        <h2 className="welcome-title">Welcome to ProductDNA</h2>
        <p className="welcome-sub">Register your device to access its Digital Product Passport.</p>

        {/* Primary 3 actions: Scan QR Code, Enter Serial Number, Sign In */}
        <form
          className="welcome-search-row"
          onSubmit={(e) => {
            e.preventDefault();
            void performLookup(query);
          }}
        >
          <input
            type="text"
            className="welcome-input"
            placeholder="Enter Device Serial Number or ProductDNA ID (e.g., PDNA-...)"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
          />
          <button type="submit" className="btn-primary" disabled={searching || !query.trim()}>
            <Search size={15} />
            <span>{searching ? 'Checking…' : 'Lookup Serial'}</span>
          </button>
          <button type="button" className="btn-secondary" onClick={handleAutoDetect} disabled={detecting}>
            <Cpu size={15} />
            <span>{detecting ? 'Detecting…' : 'Auto-Detect This PC'}</span>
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
            <span>Scan QR Code</span>
          </button>
          {!profile && (
            <button type="button" className="btn-secondary" onClick={onOpenAuth}>
              <UserCheck size={15} />
              <span>Sign In</span>
            </button>
          )}
        </form>

        {/* Camera QR Scanner Modal/Drawer */}
        {cameraOpen && (
          <div className="qr-scanner-box">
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

      {/* Lookup Results */}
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
            <span>Manufacturer Passport Found</span>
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
                {lookupState.passport.device.has_pending_transfer
                  ? 'Pending Ownership Transfer'
                  : lookupState.passport.device.is_claimed
                    ? 'Claimed by Current Owner'
                    : 'Unclaimed (Factory Ready)'}
              </span>
            </div>
          </div>

          <div className="form-actions" style={{ marginBottom: 16 }}>
            <button type="button" className="btn-secondary" onClick={() => onOpenPublicPassport(lookupState.deviceId)}>
              <ExternalLink size={14} /> View Public Passport
            </button>
          </div>

          {actionMsg && (
            <div className={`alert-banner ${actionMsg.type === 'ok' ? 'alert-ok' : 'alert-err'}`} style={{ marginBottom: 12 }}>
              {actionMsg.type === 'ok' ? <CheckCircle2 size={15} /> : <AlertTriangle size={15} />}
              <span>{actionMsg.text}</span>
            </div>
          )}

          {(!lookupState.passport.device.is_claimed || lookupState.passport.device.has_pending_transfer) ? (
            <form onSubmit={handleClaim} className="claim-box">
              <div className="sub-section-label">
                {lookupState.passport.device.has_pending_transfer
                  ? 'Accept Ownership Transfer'
                  : 'Claim Device Ownership'}
              </div>
              <p className="text-muted-sm" style={{ marginBottom: 10 }}>
                {lookupState.passport.device.has_pending_transfer
                  ? 'An ownership transfer is pending for this device. Sign in to accept ownership.'
                  : 'Scanning the QR code identifies the device. Sign in to claim and link ownership to your account.'}
              </p>

              {!profile ? (
                <button type="button" className="btn-primary" onClick={onOpenAuth}>
                  <UserCheck size={14} /> Sign In to Claim Ownership
                </button>
              ) : lookupState.passport.device.has_pending_transfer ? (
                <button type="submit" className="btn-primary" disabled={claiming}>
                  <KeyRound size={14} />
                  <span>{claiming ? 'Accepting…' : 'Accept Ownership Transfer'}</span>
                </button>
              ) : (
                <button type="submit" className="btn-primary" disabled={claiming}>
                  <KeyRound size={14} />
                  <span>{claiming ? 'Claiming…' : 'Claim Device Ownership'}</span>
                </button>
              )}
            </form>
          ) : (
            <div className="role-warn-box">
              This device is already claimed by an active owner. Only a peer-to-peer ownership transfer initiated by the
              current owner can change ownership.
            </div>
          )}
        </div>
      )}

      {lookupState.kind === 'not_found' && (
        <div className="card">
          <div className="section-header">
            <span className="section-icon"><AlertTriangle size={16} /></span>
            <span>Device Not Registered</span>
            <div className="section-header-action">
              <span className="badge badge-muted">Not Registered</span>
            </div>
          </div>

          <p className="text-muted-sm" style={{ marginBottom: 14 }}>
            No manufacturer passport was found for <strong>{lookupState.query}</strong>. ProductDNA does not generate
            unverified manufacturing records automatically. Submit a registration request below to notify the manufacturer.
          </p>

          {reqSubmitted ? (
            <div className="alert-banner alert-ok">
              <CheckCircle2 size={15} />
              <span>Registration request submitted. The manufacturer can review it in the Manufacturer Portal.</span>
            </div>
          ) : (
            <form onSubmit={handleRequestRegistration} className="form-stack">
              <div className="form-grid-3">
                <div className="form-field">
                  <label>Brand</label>
                  <input type="text" value={reqBrand} onChange={(e) => setReqBrand(e.target.value)} placeholder="e.g., Lenovo" />
                </div>
                <div className="form-field">
                  <label>Model</label>
                  <input type="text" value={reqModel} onChange={(e) => setReqModel(e.target.value)} placeholder="e.g., LOQ 15IRX9" />
                </div>
                <div className="form-field">
                  <label>Your Contact Email</label>
                  <input type="email" value={reqEmail} onChange={(e) => setReqEmail(e.target.value)} placeholder="you@example.com" />
                </div>
              </div>
              <div className="form-field">
                <label>Notes for Manufacturer</label>
                <input
                  type="text"
                  value={reqNotes}
                  onChange={(e) => setReqNotes(e.target.value)}
                  placeholder="Purchase date, retailer, or serial details..."
                />
              </div>
              <button type="submit" className="btn-primary" style={{ width: 'fit-content' }}>
                <Send size={14} /> Submit Manufacturer Registration Request
              </button>
            </form>
          )}
        </div>
      )}
    </div>
  );
}
