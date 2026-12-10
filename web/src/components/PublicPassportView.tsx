// src/components/PublicPassportView.tsx
import { useEffect, useState } from 'react';
import {
  ShieldCheck,
  AlertTriangle,
  Cpu,
  History,
  Sparkles,
  Lock,
  ArrowLeft,
  CheckCircle2,
  Clock,
  Activity,
  Factory,
  Recycle,
} from 'lucide-react';
import { supabase, verificationStatusMeta } from '../lib/supabase';
import type { PublicPassport } from '../types';
import { QrCodeCard } from './QrCodeCard';
import { PassportAssistant } from './PassportAssistant';

interface Props {
  deviceId: string;
  embeddedPassport?: PublicPassport | null;
  onExitPublicView?: () => void;
}

export function PublicPassportView({ deviceId, embeddedPassport, onExitPublicView }: Props) {
  const [fetchedPassport, setFetchedPassport] = useState<PublicPassport | null>(null);
  const [loading, setLoading] = useState(!embeddedPassport);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (embeddedPassport) return;
    let active = true;

    supabase
      .rpc('get_public_passport', { p_device_id: deviceId })
      .then(({ data, error: rpcErr }) => {
        if (!active) return;
        if (rpcErr) {
          setError(rpcErr.message || 'Unable to load public passport.');
        } else if (!data) {
          setError(`No registered Digital Product Passport found for "${deviceId}".`);
        } else {
          setFetchedPassport(data as PublicPassport);
        }
        setLoading(false);
      });

    return () => {
      active = false;
    };
  }, [deviceId, embeddedPassport]);

  const passport = embeddedPassport ?? fetchedPassport;

  if (loading) {
    return (
      <div className="public-shell">
        <div className="card public-status-card">
          <div className="placeholder-center">Loading Digital Product Passport…</div>
        </div>
      </div>
    );
  }

  if (error || !passport) {
    return (
      <div className="public-shell">
        <div className="card public-status-card">
          <AlertTriangle size={32} style={{ color: 'var(--warning)', marginBottom: 10 }} />
          <h2>Passport Not Registered</h2>
          <p className="text-muted-sm">{error || 'This passport could not be loaded.'}</p>
          {onExitPublicView && (
            <button type="button" className="btn-secondary" style={{ marginTop: 14 }} onClick={onExitPublicView}>
              <ArrowLeft size={14} /> Back to ProductDNA
            </button>
          )}
        </div>
      </div>
    );
  }

  const { device, original_hardware, hardware, latest_flags, trust_score, lifecycle_events } = passport;
  const vMeta = verificationStatusMeta(device.verification_status);
  const origHw = original_hardware || hardware;
  const recs = trust_score?.analysis?.maintenance_recommendations || [];

  const ownershipHistory = lifecycle_events.filter((e) =>
    ['registration', 'first_ownership_claim', 'ownership_transfer'].includes(e.event_type)
  );
  const serviceHistory = lifecycle_events.filter((e) =>
    ['hardware_upgrade', 'repair', 'component_replacement'].includes(e.event_type)
  );
  const refurbEvents = lifecycle_events.filter((e) => e.event_type === 'refurbishment');
  const recycleEvents = lifecycle_events.filter((e) => e.event_type === 'recycling');

  const summarizeSpecs = (snap: typeof hardware) => {
    const r = snap.ram?.[0];
    const d = snap.disks?.[0];
    const g = snap.gpus?.[0] || snap.gpu;
    return {
      cpu: snap.cpu?.model || '—',
      ram: r?.summary?.installed_gb ? `${r.summary.installed_gb} GB` : r?.summary?.total_gb ? `${r.summary.total_gb} GB` : '—',
      storage: d?.physical_drives?.[0] ? `${d.physical_drives[0].model} (${d.physical_drives[0].size_gb ?? '?'} GB)` : '—',
      gpu: g?.name || '—',
      bios: snap.bios?.version || '—',
      battery: snap.battery?.available === false ? 'No Battery' : snap.battery?.health_pct != null ? `${snap.battery.health_pct}% health` : '—',
    };
  };

  const origSpecs = summarizeSpecs(origHw);
  const currSpecs = summarizeSpecs(hardware);

  return (
    <div className="public-shell">
      <div className="public-banner">
        <div className="public-banner-left">
          <div className="sidebar-logo" style={{ marginBottom: 0 }}>
            <ShieldCheck size={20} />
          </div>
          <div>
            <div className="header-eyebrow">
              <span>ProductDNA · Public Digital Product Passport</span>
              <span className="badge badge-info">Read-Only</span>
            </div>
            <h1 className="header-title">{device.brand || ''} {device.model_name || device.nickname}</h1>
            <div className="public-sub">
              <span>{device.manufacturer_name || 'Manufacturer'}</span>
              <span>·</span>
              <span className="mono-val">{device.device_id}</span>
            </div>
          </div>
        </div>

        <div className="public-banner-right">
          <span className={`badge badge-${vMeta.badgeType}`}>{vMeta.label}</span>
          <span className="badge badge-muted">Stage: {device.lifecycle_stage || 'manufactured'}</span>
          {onExitPublicView && (
            <button type="button" className="btn-secondary" onClick={onExitPublicView}>
              <ArrowLeft size={14} /> Exit Public View
            </button>
          )}
        </div>
      </div>

      <div className="privacy-pill">
        <Lock size={13} />
        <span>
          Public Passport: Owner personal details, login credentials, internal IDs, hostnames, MAC/IP addresses, and raw serials are hidden.
        </span>
      </div>

      {/* Feature 2: Plain-Language Buyer Verdict + Collapsed Breakdown */}
      {trust_score && (trust_score.analysis?.plain_summary || (trust_score.breakdown && trust_score.breakdown.length > 0)) && (
        <div className="card card-full">
          {trust_score.analysis?.plain_summary && (() => {
            const plain = trust_score.analysis.plain_summary;
            const badgeCls =
              plain.badge === 'verified_original'
                ? 'badge-success'
                : plain.badge === 'authorized_upgrade'
                  ? 'badge-info'
                  : 'badge-warning';
            const badgeText =
              plain.badge === 'verified_original'
                ? 'Verified Original'
                : plain.badge === 'authorized_upgrade'
                  ? 'Authorized Upgrade'
                  : 'Needs Inspection';
            return (
              <div className="plain-verdict-box" style={{ marginBottom: trust_score.breakdown?.length ? 10 : 0 }}>
                <div className="plain-verdict-top">
                  <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                    <ShieldCheck size={15} />
                    <strong>Plain-Language Verdict</strong>
                  </div>
                  <span className={`badge ${badgeCls}`}>{badgeText}</span>
                </div>
                <p className="plain-verdict-text">{plain.summary}</p>
              </div>
            );
          })()}

          {Array.isArray(trust_score.breakdown) && trust_score.breakdown.length > 0 && (
            <details className="breakdown-collapsible">
              <summary>Trust Score Breakdown ({trust_score.breakdown.length} factor{trust_score.breakdown.length === 1 ? '' : 's'})</summary>
              <div className="breakdown-list" style={{ marginTop: 10 }}>
                {trust_score.breakdown.map((item, i) => (
                  <div key={i} className="breakdown-item">
                    <span className="breakdown-factor">{item.factor}</span>
                    <span className={`breakdown-points ${item.points < 0 ? 'neg' : 'zero'}`}>
                      {item.points === 0 ? '+0' : item.points}
                    </span>
                    <p className="breakdown-reason">{item.reason}</p>
                  </div>
                ))}
              </div>
            </details>
          )}
        </div>
      )}

      {/* Manufacturing, Warranty & QR */}
      <div className="dash-row">
        <div className="card">
          <div className="card-hdr">
            <Factory size={15} />
            <span>Manufacturing & Warranty Information</span>
          </div>
          <div className="detail-grid">
            <div className="stat-item">
              <span className="stat-label">Manufacturer</span>
              <span className="stat-value">{device.manufacturer_name || '—'}</span>
            </div>
            <div className="stat-item">
              <span className="stat-label">Brand / Model</span>
              <span className="stat-value">{device.brand || '—'} {device.model_name || ''}</span>
            </div>
            <div className="stat-item">
              <span className="stat-label">Manufacturing Date</span>
              <span className="stat-value">{device.manufacturing_date || '—'}</span>
            </div>
            <div className="stat-item">
              <span className="stat-label">Manufacturing Location</span>
              <span className="stat-value">{device.manufacturing_location || '—'}</span>
            </div>
            <div className="stat-item">
              <span className="stat-label">Warranty Coverage</span>
              <span className="stat-value">
                {device.warranty_months ? `${device.warranty_months} months` : '—'}
                {device.warranty_expiry ? ` (until ${device.warranty_expiry})` : ''}
              </span>
            </div>
            <div className="stat-item">
              <span className="stat-label">Warranty Terms</span>
              <span className="stat-value">{device.warranty_terms || '—'}</span>
            </div>
          </div>
        </div>

        <div className="card">
          <div className="card-hdr">
            <Clock size={15} />
            <span>Health, Trust & Shareable QR</span>
          </div>
          <div className="passport-metrics-grid" style={{ marginBottom: 14 }}>
            <div className="passport-kpi">
              <span className="stat-label">Trust Score (Integrity)</span>
              <span className="passport-kpi-num">{trust_score ? `${trust_score.score} / 100` : '—'}</span>
            </div>
            <div className="passport-kpi">
              <span className="stat-label">Health & RUL (Estimated)</span>
              <span className="passport-kpi-num">
                {trust_score?.health_score ?? trust_score?.analysis?.health_score ?? '—'}/100 ·{' '}
                {trust_score?.rul_months != null ? `~${trust_score.rul_months}m` : '—'}
              </span>
            </div>
          </div>
          <QrCodeCard deviceId={device.device_id} compact />
        </div>
      </div>

      {/* Original Hardware vs Current Hardware */}
      <div className="card card-full">
        <div className="card-hdr">
          <Cpu size={15} />
          <span>Original Manufacturing Hardware vs. Current Hardware</span>
        </div>
        <div className="modules-table">
          <div className="modules-table-hdr" style={{ gridTemplateColumns: '140px 1fr 1fr' }}>
            <span>Subsystem</span>
            <span>Original Manufacturing Profile</span>
            <span>Current Scanned Hardware</span>
          </div>
          {[
            ['Processor', origSpecs.cpu, currSpecs.cpu],
            ['Memory (RAM)', origSpecs.ram, currSpecs.ram],
            ['Storage', origSpecs.storage, currSpecs.storage],
            ['Graphics', origSpecs.gpu, currSpecs.gpu],
            ['BIOS Firmware', origSpecs.bios, currSpecs.bios],
            ['Battery', origSpecs.battery, currSpecs.battery],
          ].map(([label, o, c]) => (
            <div key={label} className="modules-table-row" style={{ gridTemplateColumns: '140px 1fr 1fr' }}>
              <span style={{ color: 'var(--text-muted)' }}>{label}</span>
              <span>{o}</span>
              <span style={{ color: o !== c && c !== '—' ? 'var(--warning)' : 'var(--text)' }}>{c}</span>
            </div>
          ))}
        </div>
      </div>

      {/* Changes & AI Recommendations */}
      <div className="dash-row">
        <div className="card">
          <div className="card-hdr">
            <Activity size={15} />
            <span>Hardware Verification Alerts ({latest_flags.length})</span>
          </div>
          {latest_flags.length === 0 ? (
            <div className="all-clean-box small">
              <CheckCircle2 size={18} style={{ color: 'var(--success)' }} />
              <span>Current hardware matches the original manufacturing profile.</span>
            </div>
          ) : (
            <div className="flags-list">
              {latest_flags.map((f, i) => (
                <div key={i} className={`flag-row flag-${f.severity || 'info'}`}>
                  <div className="flag-body">
                    <span className="flag-component">{f.component?.toUpperCase()}</span>
                    <span className="flag-msg">{f.message}</span>
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>

        <div className="card">
          <div className="card-hdr">
            <Sparkles size={15} />
            <span>AI Health & Maintenance Recommendations</span>
          </div>
          {recs.length > 0 ? (
            <ul className="recs-list">
              {recs.map((r, i) => (
                <li key={i} className="rec-item">
                  <CheckCircle2 size={13} style={{ color: 'var(--accent)', flexShrink: 0, marginTop: 2 }} />
                  <span>{r}</span>
                </li>
              ))}
            </ul>
          ) : (
            <p className="text-muted-sm">No maintenance issues predicted.</p>
          )}
        </div>
      </div>

      {/* Repair, Ownership, Refurbishment & Recycling History */}
      <div className="dash-row">
        <div className="card">
          <div className="card-hdr">
            <History size={15} />
            <span>Repair & Upgrade History ({serviceHistory.length})</span>
          </div>
          {serviceHistory.length === 0 ? (
            <p className="text-muted-sm">No repairs or hardware upgrades recorded.</p>
          ) : (
            <div className="timeline-list">
              {serviceHistory.map((ev, i) => {
                const centerAddr =
                  ev.service_center_address ||
                  (ev.metadata?.service_center_address as string | undefined) ||
                  null;
                const didChangePart =
                  ev.part_changed ??
                  (ev.metadata?.part_changed as boolean | undefined) ??
                  Boolean(ev.component);

                return (
                  <div key={i} className="timeline-item">
                    <div className="timeline-top">
                      <strong>{ev.title}</strong>
                      <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
                        <span className={`badge ${didChangePart ? 'badge-info' : 'badge-muted'}`}>
                          {didChangePart ? 'Part Changed: Yes' : 'Part Changed: No'}
                        </span>
                        <span
                          className={`badge ${
                            ev.verification_status === 'verified'
                              ? 'badge-success'
                              : ev.verification_status === 'rejected'
                                ? 'badge-danger'
                                : ev.verification_status === 'verification_pending'
                                  ? 'badge-warning'
                                  : 'badge-muted'
                          }`}
                        >
                          {ev.verification_status === 'verified'
                            ? 'Validated by Scan'
                            : ev.verification_status === 'rejected'
                              ? 'Scan Mismatch'
                              : ev.verification_status === 'not_applicable'
                                ? 'Not Scan-Verifiable'
                                : ev.verification_status.replace(/_/g, ' ')}
                        </span>
                      </div>
                    </div>
                    <div className="timeline-meta">
                      {ev.organization && <span>Center: {ev.organization} · </span>}
                      {ev.component && <span>{ev.component.toUpperCase()} · </span>}
                      <span>{new Date(ev.created_at).toLocaleDateString()}</span>
                    </div>
                    {centerAddr && (
                      <div className="timeline-meta" style={{ textTransform: 'none', color: 'var(--text)' }}>
                        <span>Address: {centerAddr}</span>
                      </div>
                    )}
                    {ev.description && <p className="timeline-desc">{ev.description}</p>}
                    {ev.verification_notes && <p className="timeline-note">{ev.verification_notes}</p>}
                  </div>
                );
              })}
            </div>
          )}
        </div>

        <div className="card">
          <div className="card-hdr">
            <Recycle size={15} />
            <span>Ownership, Refurbishment & Recycling</span>
          </div>
          <div className="detail-grid" style={{ marginBottom: 12 }}>
            <div className="stat-item">
              <span className="stat-label">Refurbishment Status</span>
              <span className="stat-value">
                {refurbEvents.length > 0 ? refurbEvents[0].title : 'Original Factory Condition'}
              </span>
            </div>
            <div className="stat-item">
              <span className="stat-label">Recycling Status</span>
              <span className="stat-value">
                {recycleEvents.length > 0 || device.lifecycle_stage === 'recycled'
                  ? 'Recycled / End-of-Life Processed'
                  : 'Active Lifecycle'}
              </span>
            </div>
          </div>

          <div className="timeline-list">
            {ownershipHistory.map((ev, i) => (
              <div key={i} className="timeline-item">
                <div className="timeline-top">
                  <strong>{ev.title}</strong>
                  <span className="badge badge-info">{ev.event_type.replace(/_/g, ' ')}</span>
                </div>
                <div className="timeline-meta">
                  <span>{ev.actor_role || 'stakeholder'}</span>
                  {ev.organization && <span>· {ev.organization}</span>}
                  <span>· {new Date(ev.created_at).toLocaleDateString()}</span>
                </div>
              </div>
            ))}
          </div>
        </div>
      </div>

      {/* Feature 3: Ask This Device Assistant */}
      <PassportAssistant deviceId={device.device_id} />
    </div>
  );
}
