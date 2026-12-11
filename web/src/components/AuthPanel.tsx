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
  Lock,
  Globe,
  Save,
} from 'lucide-react';
import {
  supabase,
  AGENT_API_URL,
  ROLE_LABELS,
  ROLE_PERMISSIONS,
  getErrorMessage,
} from '../lib/supabase';
import type { AgentLanguage, UserAgentPreferences, UserProfile, UserRole } from '../types';
import { WeeklyDigestCard } from './WeeklyDigestCard';

interface Props {
  profile: UserProfile | null;
  accessToken?: string | null;
  selectedDeviceId?: string | null;
  preferences?: UserAgentPreferences;
  onPreferencesUpdated?: (prefs: UserAgentPreferences) => void;
  onAuthChange: (linkedDeviceId?: string, redirectToDashboard?: boolean) => Promise<void>;
  onGoToAutoDetect?: () => void;
}

const ALL_ROLES: UserRole[] = [
  'owner',
  'manufacturer',
  'service_center',
  'refurbisher',
  'recycler',
];

function formatUserCode(profile: UserProfile): string {
  if (profile.user_code) return profile.user_code;
  const prefix = profile.role === 'manufacturer' ? 'MFG' : 'USR';
  return `${prefix}-${profile.id.replace(/-/g, '').slice(0, 8).toUpperCase()}`;
}

export function AuthPanel({
  profile,
  accessToken = null,
  selectedDeviceId = null,
  preferences,
  onPreferencesUpdated,
  onAuthChange,
  onGoToAutoDetect,
}: Props) {
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [busy, setBusy] = useState(false);
  const [feedback, setFeedback] = useState<{ type: 'ok' | 'err'; text: string } | null>(null);

  const [draftPrefs, setDraftPrefs] = useState<Partial<UserAgentPreferences>>({});
  const [savingPrefs, setSavingPrefs] = useState(false);

  const prefLang = draftPrefs.preferred_language ?? preferences?.preferred_language ?? 'en';
  const weeklyEnabled = draftPrefs.weekly_digest_enabled ?? preferences?.weekly_digest_enabled ?? true;
  const inAppEnabled = draftPrefs.digest_in_app_enabled ?? preferences?.digest_in_app_enabled ?? true;
  const emailEnabled = draftPrefs.digest_email_enabled ?? preferences?.digest_email_enabled ?? false;

  const handleSavePreferences = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!accessToken) return;
    setSavingPrefs(true);
    setFeedback(null);
    try {
      const res = await fetch(`${AGENT_API_URL}/agents/preferences`, {
        method: 'PUT',
        headers: {
          'Content-Type': 'application/json',
          Authorization: `Bearer ${accessToken}`,
        },
        body: JSON.stringify({
          preferred_language: prefLang,
          weekly_digest_enabled: weeklyEnabled,
          digest_in_app_enabled: inAppEnabled,
          digest_email_enabled: emailEnabled,
        }),
        signal: AbortSignal.timeout(10000),
      });
      const body = await res.json().catch(() => ({}));
      if (!res.ok || !body.ok || !body.preferences) {
        throw new Error(body.error || 'Could not save preferences.');
      }
      onPreferencesUpdated?.(body.preferences as UserAgentPreferences);
      setDraftPrefs({});
      setFeedback({ type: 'ok', text: 'Language & weekly digest preferences saved.' });
    } catch (err: unknown) {
      setFeedback({ type: 'err', text: getErrorMessage(err, 'Failed to save preferences.') });
    } finally {
      setSavingPrefs(false);
    }
  };

  const handleSignIn = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setFeedback(null);

    try {
      const { data, error } = await supabase.auth.signInWithPassword({
        email: email.trim(),
        password,
      });
      if (error) throw error;

      const userId = data.user?.id;
      if (userId) {
        const { data: prof } = await supabase
          .from('user_profiles')
          .select('role')
          .eq('id', userId)
          .limit(1)
          .maybeSingle();

        const resolvedRole = (prof?.role || data.user?.user_metadata?.role || 'owner') as string;
        if (resolvedRole === 'owner' || resolvedRole === 'buyer') {
          await supabase.auth.signOut();
          throw new Error(
            'Device owners cannot sign in with a password or from another device. Open the app on your registered device and use Auto-Detect.'
          );
        }
      }

      setFeedback({ type: 'ok', text: 'Signed in successfully.' });
      await onAuthChange(undefined, true);
    } catch (err: unknown) {
      setFeedback({ type: 'err', text: getErrorMessage(err, 'Sign in failed.') });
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
            <span>{profile ? 'ProductDNA Account' : 'Manufacturer & Partner Sign In'}</span>
          </div>

          {profile ? (
            <div className="form-stack">
              <div className="detail-grid">
                <div className="stat-item">
                  <span className="stat-label">Generated User ID</span>
                  <span className="stat-value mono-val">{formatUserCode(profile)}</span>
                </div>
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
                {profile.phone && (
                  <div className="stat-item">
                    <span className="stat-label">Phone Number</span>
                    <span className="stat-value">{profile.phone}</span>
                  </div>
                )}
                {profile.locality && (
                  <div className="stat-item">
                    <span className="stat-label">Locality</span>
                    <span className="stat-value">{profile.locality}</span>
                  </div>
                )}
                {profile.organization && (
                  <div className="stat-item">
                    <span className="stat-label">Organization</span>
                    <span className="stat-value">{profile.organization}</span>
                  </div>
                )}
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

              {/* Language & Weekly Digest Preferences */}
              <form onSubmit={handleSavePreferences} className="claim-box form-stack" style={{ marginTop: 8 }}>
                <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                  <Globe size={15} style={{ color: 'var(--accent)' }} />
                  <strong style={{ fontSize: 13 }}>AI Language & Weekly Digest Preferences</strong>
                </div>

                <div className="form-field">
                  <label>Preferred Language (Next Best Action & Weekly Digest)</label>
                  <select value={prefLang} onChange={(e) => setDraftPrefs((prev) => ({ ...prev, preferred_language: e.target.value as AgentLanguage }))}>
                    <option value="en">English (EN)</option>
                    <option value="hi">हिन्दी / Hindi (HI)</option>
                    <option value="mr">मराठी / Marathi (MR)</option>
                  </select>
                </div>

                <label style={{ display: 'flex', alignItems: 'center', gap: 8, fontSize: 12, cursor: 'pointer' }}>
                  <input
                    type="checkbox"
                    checked={weeklyEnabled}
                    onChange={(e) => setDraftPrefs((prev) => ({ ...prev, weekly_digest_enabled: e.target.checked }))}
                  />
                  <span>Enable Weekly Digest notifications (only sent when meaningful changes occur)</span>
                </label>

                <label style={{ display: 'flex', alignItems: 'center', gap: 8, fontSize: 12, cursor: 'pointer' }}>
                  <input
                    type="checkbox"
                    checked={inAppEnabled}
                    onChange={(e) => setDraftPrefs((prev) => ({ ...prev, digest_in_app_enabled: e.target.checked }))}
                    disabled={!weeklyEnabled}
                  />
                  <span>Deliver in-app digest notifications on dashboard</span>
                </label>

                <label style={{ display: 'flex', alignItems: 'center', gap: 8, fontSize: 12, cursor: 'pointer' }}>
                  <input
                    type="checkbox"
                    checked={emailEnabled}
                    onChange={(e) => setDraftPrefs((prev) => ({ ...prev, digest_email_enabled: e.target.checked }))}
                    disabled={!weeklyEnabled}
                  />
                  <span>Also send digest by email (when SMTP is configured on backend)</span>
                </label>

                <button type="submit" className="btn-primary-sm" disabled={savingPrefs || !accessToken} style={{ width: 'fit-content' }}>
                  <Save size={13} />
                  <span>{savingPrefs ? 'Saving…' : 'Save Preferences'}</span>
                </button>
              </form>
            </div>
          ) : (
            <form onSubmit={handleSignIn} className="form-stack">
              <div className="alert-banner alert-info" style={{ background: 'rgba(59,130,246,0.08)', border: '1px solid rgba(59,130,246,0.25)' }}>
                <Lock size={15} />
                <span>
                  Manufacturer and partner accounts are provisioned manually in the backend and cannot be created from the UI.
                  Device owners sign in directly from their own device using Auto-Detect.
                </span>
              </div>

              <div className="form-field">
                <label>Backend Account Email</label>
                <input
                  type="email"
                  required
                  value={email}
                  onChange={(e) => setEmail(e.target.value)}
                  placeholder="manufacturer@company.com"
                />
              </div>

              <div className="form-field">
                <label>Password</label>
                <input
                  type="password"
                  required
                  minLength={6}
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  placeholder="Enter password"
                />
              </div>

              <div className="form-actions">
                <button type="submit" className="btn-primary" disabled={busy}>
                  <UserCheck size={14} />
                  <span>{busy ? 'Signing In…' : 'Sign In'}</span>
                </button>
                {onGoToAutoDetect && (
                  <button type="button" className="btn-secondary" onClick={onGoToAutoDetect}>
                    <Cpu size={14} />
                    <span>Device Owner? Auto-Detect This PC</span>
                  </button>
                )}
              </div>
            </form>
          )}
        </div>

        {/* Role Reference */}
        <div className="card">
          <div className="section-header">
            <span className="section-icon"><Shield size={16} /></span>
            <span>Access & Device-Bound Security</span>
          </div>
          <div className="timeline-list">
            {ALL_ROLES.map((r) => (
              <div key={r} className="timeline-item">
                <div className="timeline-top">
                  <strong>{ROLE_LABELS[r]}</strong>
                  {profile?.role === r && <span className="badge badge-success">Active</span>}
                  {r === 'manufacturer' && <span className="badge badge-muted">Backend-Only Provisioning</span>}
                  {r === 'owner' && <span className="badge badge-info">Device-Bound Auto-Detect</span>}
                </div>
                <div className="timeline-meta">{ROLE_PERMISSIONS[r].join(' · ')}</div>
              </div>
            ))}
          </div>
        </div>
      </div>

      {profile && (
        <WeeklyDigestCard
          deviceId={selectedDeviceId || ''}
          accessToken={accessToken}
          language={prefLang}
        />
      )}
    </div>
  );
}
