// src/components/AuthPanel.tsx
import { useState } from 'react';
import {
  UserCheck,
  LogOut,
  Shield,
  KeyRound,
  CheckCircle2,
  AlertCircle,
  Cpu,
  ShieldCheck,
  AlertTriangle,
} from 'lucide-react';
import {
  supabase,
  AGENT_API_URL,
  ROLE_LABELS,
  ROLE_PERMISSIONS,
  getErrorMessage,
} from '../lib/supabase';
import type { PublicPassport, UserProfile, UserRole } from '../types';

interface Props {
  profile: UserProfile | null;
  onAuthChange: (linkedDeviceId?: string, redirectToDashboard?: boolean) => Promise<void>;
}

const SIGNUP_ROLES: UserRole[] = [
  'owner',
  'buyer',
  'manufacturer',
  'service_center',
  'refurbisher',
  'recycler',
];

export function AuthPanel({ profile, onAuthChange }: Props) {
  const [mode, setMode] = useState<'signin' | 'signup'>('signin');
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [fullName, setFullName] = useState('');
  const [organization, setOrganization] = useState('');
  const [role, setRole] = useState<UserRole>('owner');

  // Integrated Device Authenticity Check & Claim during Account Creation
  const [productQuery, setProductQuery] = useState('');
  const [claimOnSignup, setClaimOnSignup] = useState(true);
  const [detectingHw, setDetectingHw] = useState(false);
  const [checkingProduct, setCheckingProduct] = useState(false);
  const [productCheck, setProductCheck] = useState<
    | { kind: 'idle' }
    | { kind: 'real'; deviceId: string; passport: PublicPassport }
    | { kind: 'fake_or_unregistered'; query: string }
    | { kind: 'error'; message: string }
  >({ kind: 'idle' });

  const [busy, setBusy] = useState(false);
  const [feedback, setFeedback] = useState<{ type: 'ok' | 'err'; text: string } | null>(null);

  const verifyProductAuthenticity = async (rawQuery: string) => {
    const q = rawQuery.trim();
    if (!q) return;
    setCheckingProduct(true);
    try {
      const { data, error } = await supabase.rpc('lookup_device_public', { p_query: q });
      if (error) throw error;
      if (!data || !data.found) {
        setProductCheck({ kind: 'fake_or_unregistered', query: q });
      } else {
        setProductCheck({
          kind: 'real',
          deviceId: data.device_id,
          passport: data.passport as PublicPassport,
        });
      }
    } catch (err: unknown) {
      const msg = getErrorMessage(err, 'Could not verify product ID.');
      setProductCheck({
        kind: 'error',
        message: msg.includes('lookup_device_public')
          ? 'Database schema not updated yet. Run supabase/schema.sql in Supabase SQL Editor first.'
          : msg,
      });
    } finally {
      setCheckingProduct(false);
    }
  };

  const handleAutoDetectThisPc = async () => {
    setDetectingHw(true);
    setFeedback(null);
    try {
      const res = await fetch(`${AGENT_API_URL}/hardware`, { signal: AbortSignal.timeout(30000) });
      const data = await res.json();
      if (!res.ok || !data.ok) {
        throw new Error(data.error || 'Local agent unavailable.');
      }
      const detected = data.detected_serial || data.suggested_device_id;
      if (!detected) {
        throw new Error('Could not read a unique serial or ProductDNA ID from this PC.');
      }
      setProductQuery(detected);
      await verifyProductAuthenticity(detected);
    } catch (err: unknown) {
      setProductCheck({
        kind: 'error',
        message: `${getErrorMessage(err, 'Auto-detect failed.')} (Start python diagnostic_agent/api_server.py or enter the Serial/Device ID manually.)`,
      });
    } finally {
      setDetectingHw(false);
    }
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setFeedback(null);

    try {
      let claimedDeviceId: string | undefined;
      let signedInNow = mode === 'signin';

      if (mode === 'signin') {
        const { error } = await supabase.auth.signInWithPassword({ email: email.trim(), password });
        if (error) throw error;
        setFeedback({ type: 'ok', text: 'Signed in successfully.' });
      } else {
        const { data, error } = await supabase.auth.signUp({
          email: email.trim(),
          password,
          options: {
            data: {
              full_name: fullName.trim(),
              organization: organization.trim(),
              role,
            },
          },
        });
        if (error) throw error;
        signedInNow = Boolean(data.session);

        if (data.session && productCheck.kind === 'real' && claimOnSignup && !productCheck.passport.device.is_claimed) {
          const { error: claimErr } = await supabase.rpc('claim_device', {
            p_device_id: productCheck.deviceId,
          });
          if (claimErr) {
            setFeedback({
              type: 'err',
              text: `Account created, but device claim failed: ${getErrorMessage(claimErr)}`,
            });
          } else {
            claimedDeviceId = productCheck.deviceId;
          }
        }

        if (!claimedDeviceId) {
          setFeedback({
            type: 'ok',
            text: data.session
              ? `Account created as ${ROLE_LABELS[role]}.`
              : 'Account created. Confirm your email if required, then sign in.',
          });
        }
      }

      await onAuthChange(claimedDeviceId, signedInNow);
    } catch (err: unknown) {
      setFeedback({ type: 'err', text: getErrorMessage(err, 'Authentication failed.') });
    } finally {
      setBusy(false);
    }
  };

  const handleSignOut = async () => {
    setBusy(true);
    await supabase.auth.signOut();
    await onAuthChange(undefined, false);
    setBusy(false);
  };

  return (
    <div className="dash">
      {feedback && (
        <div className={`alert-banner ${feedback.type === 'ok' ? 'alert-ok' : 'alert-err'}`}>
          {feedback.type === 'ok' ? <CheckCircle2 size={15} /> : <AlertCircle size={15} />}
          <span>{feedback.text}</span>
        </div>
      )}

      <div className="dash-row">
        <div className="card">
          <div className="section-header">
            <span className="section-icon"><KeyRound size={16} /></span>
            <span>{profile ? 'Unified ProductDNA Account' : mode === 'signin' ? 'Sign In to ProductDNA' : 'Create ProductDNA Account'}</span>
          </div>

          {profile ? (
            <div className="form-stack">
              <div className="detail-grid">
                <div className="stat-item">
                  <span className="stat-label">Name</span>
                  <span className="stat-value">{profile.full_name || profile.email}</span>
                </div>
                <div className="stat-item">
                  <span className="stat-label">Email</span>
                  <span className="stat-value">{profile.email}</span>
                </div>
                <div className="stat-item">
                  <span className="stat-label">Role</span>
                  <span className="badge badge-info">{ROLE_LABELS[profile.role] || profile.role}</span>
                </div>
                <div className="stat-item">
                  <span className="stat-label">Organization</span>
                  <span className="stat-value">{profile.organization || '—'}</span>
                </div>
              </div>

              <div>
                <div className="sub-section-label">Permissions</div>
                <ul className="recs-list">
                  {(ROLE_PERMISSIONS[profile.role] || []).map((p) => (
                    <li key={p} className="rec-item">
                      <CheckCircle2 size={13} style={{ color: 'var(--success)', marginTop: 2 }} />
                      <span>{p}</span>
                    </li>
                  ))}
                </ul>
              </div>

              <button type="button" className="btn-secondary" onClick={handleSignOut} disabled={busy} style={{ width: 'fit-content' }}>
                <LogOut size={14} />
                <span>Sign Out</span>
              </button>
            </div>
          ) : (
            <form onSubmit={handleSubmit} className="form-stack">
              <div className="auth-tabs">
                <button
                  type="button"
                  className={`btn-secondary ${mode === 'signin' ? 'tab-active' : ''}`}
                  onClick={() => setMode('signin')}
                >
                  Sign In
                </button>
                <button
                  type="button"
                  className={`btn-secondary ${mode === 'signup' ? 'tab-active' : ''}`}
                  onClick={() => setMode('signup')}
                >
                  Register Account
                </button>
              </div>

              <div className="form-field">
                <label>Email</label>
                <input type="email" required value={email} onChange={(e) => setEmail(e.target.value)} placeholder="user@example.com" />
              </div>

              <div className="form-field">
                <label>Password</label>
                <input type="password" required minLength={6} value={password} onChange={(e) => setPassword(e.target.value)} placeholder="Minimum 6 characters" />
              </div>

              {mode === 'signup' && (
                <>
                  <div className="form-field">
                    <label>Full Name</label>
                    <input type="text" value={fullName} onChange={(e) => setFullName(e.target.value)} placeholder="Your name" />
                  </div>
                  <div className="form-grid-2">
                    <div className="form-field">
                      <label>Role</label>
                      <select value={role} onChange={(e) => setRole(e.target.value as UserRole)}>
                        {SIGNUP_ROLES.map((r) => (
                          <option key={r} value={r}>{ROLE_LABELS[r]}</option>
                        ))}
                      </select>
                    </div>
                    <div className="form-field">
                      <label>Organization / Center Name (Optional)</label>
                      <input type="text" value={organization} onChange={(e) => setOrganization(e.target.value)} placeholder="Company or Service Center" />
                    </div>
                  </div>

                  {(role === 'buyer' || role === 'owner') && (
                    <div className="claim-box">
                      <div className="sub-section-label">Verify & Link Your Device (Optional)</div>
                      <p className="text-muted-sm" style={{ marginBottom: 8 }}>
                        Enter your laptop Serial / ProductDNA ID or auto-detect this PC to confirm it is genuine and link it right away.
                      </p>
                      <div className="welcome-search-row" style={{ marginTop: 0 }}>
                        <input
                          type="text"
                          className="welcome-input"
                          placeholder="Serial Number or PDNA-... ID"
                          value={productQuery}
                          onChange={(e) => setProductQuery(e.target.value)}
                        />
                        <button
                          type="button"
                          className="btn-secondary"
                          disabled={checkingProduct || !productQuery.trim()}
                          onClick={() => verifyProductAuthenticity(productQuery)}
                        >
                          {checkingProduct ? 'Checking…' : 'Check Real/Fake'}
                        </button>
                        <button
                          type="button"
                          className="btn-secondary"
                          disabled={detectingHw}
                          onClick={handleAutoDetectThisPc}
                        >
                          <Cpu size={14} />
                          <span>{detectingHw ? 'Detecting…' : 'Auto-Detect This PC'}</span>
                        </button>
                      </div>

                      {productCheck.kind === 'real' && (
                        <div style={{ marginTop: 10 }}>
                          <div className="alert-banner alert-ok" style={{ marginBottom: 8 }}>
                            <ShieldCheck size={15} />
                            <span>
                              Genuine Manufacturer Record Found: <strong>{productCheck.passport.device.brand} {productCheck.passport.device.model_name || productCheck.passport.device.nickname}</strong> ({productCheck.deviceId})
                            </span>
                          </div>
                          {!productCheck.passport.device.is_claimed && (
                            <label style={{ display: 'flex', alignItems: 'center', gap: 8, fontSize: 12, cursor: 'pointer' }}>
                              <input
                                type="checkbox"
                                checked={claimOnSignup}
                                onChange={(e) => setClaimOnSignup(e.target.checked)}
                              />
                              <span>Claim ownership of this device immediately upon account creation</span>
                            </label>
                          )}
                        </div>
                      )}

                      {productCheck.kind === 'fake_or_unregistered' && (
                        <div className="alert-banner alert-err" style={{ marginTop: 10 }}>
                          <AlertTriangle size={15} />
                          <span>
                            Not Registered: No manufacturer record found for <strong>{productCheck.query}</strong>. Product authenticity could not be verified.
                          </span>
                        </div>
                      )}

                      {productCheck.kind === 'error' && (
                        <div className="alert-banner alert-err" style={{ marginTop: 10 }}>
                          <AlertCircle size={15} />
                          <span>{productCheck.message}</span>
                        </div>
                      )}
                    </div>
                  )}
                </>
              )}

              <button type="submit" className="btn-primary" disabled={busy}>
                <UserCheck size={14} />
                <span>{busy ? 'Please wait…' : mode === 'signin' ? 'Sign In' : 'Create Account'}</span>
              </button>
            </form>
          )}
        </div>

        {/* Role Reference */}
        <div className="card">
          <div className="section-header">
            <span className="section-icon"><Shield size={16} /></span>
            <span>Stakeholder Roles & Permissions</span>
          </div>
          <div className="timeline-list">
            {SIGNUP_ROLES.map((r) => (
              <div key={r} className="timeline-item">
                <div className="timeline-top">
                  <strong>{ROLE_LABELS[r]}</strong>
                  {profile?.role === r && <span className="badge badge-success">Active</span>}
                </div>
                <div className="timeline-meta">{ROLE_PERMISSIONS[r].join(' · ')}</div>
              </div>
            ))}
          </div>
        </div>
      </div>
    </div>
  );
}
