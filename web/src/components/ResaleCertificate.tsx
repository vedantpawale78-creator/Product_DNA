// src/components/ResaleCertificate.tsx
import { Printer, ShieldCheck, CheckCircle2, AlertTriangle } from 'lucide-react';
import type { ResaleSummaryResponse } from '../types';
import { QrCodeCard } from './QrCodeCard';

interface Props {
  deviceId: string;
  data: ResaleSummaryResponse;
}

function dispositionBadgeType(disp: string): 'success' | 'info' | 'warning' | 'danger' {
  switch (disp) {
    case 'resell':
      return 'success';
    case 'reuse':
      return 'info';
    case 'repair':
      return 'warning';
    case 'recycle':
      return 'danger';
    default:
      return 'info';
  }
}

export function ResaleCertificate({ deviceId, data }: Props) {
  const { facts, listing_description, disposition } = data;
  const badge = facts.plain_summary?.badge;
  const badgeMeta =
    badge === 'verified_original'
      ? { label: 'Verified Original', cls: 'badge-success' }
      : badge === 'authorized_upgrade'
        ? { label: 'Authorized Upgrade', cls: 'badge-info' }
        : { label: 'Needs Inspection', cls: 'badge-warning' };

  return (
    <div className="card card-full resale-cert-card">
      <div className="resale-cert-header">
        <div>
          <div className="header-eyebrow">
            <ShieldCheck size={13} />
            <span>ProductDNA Verified Resale Certificate</span>
          </div>
          <h2 style={{ margin: '4px 0 2px', fontSize: 20 }}>
            {facts.brand} {facts.model_name}
          </h2>
          <div className="text-muted-sm">
            {facts.manufacturer_name || 'Manufacturer'} · Stage: {facts.lifecycle_stage}
            {facts.manufacturing_date ? ` · Mfg: ${facts.manufacturing_date}` : ''}
          </div>
        </div>

        <div style={{ display: 'flex', gap: 8, alignItems: 'center', flexWrap: 'wrap' }}>
          <span className={`badge ${badgeMeta.cls}`}>{badgeMeta.label}</span>
          <span className={`badge badge-${dispositionBadgeType(disposition)}`}>
            Suggested: {disposition.toUpperCase()}
          </span>
          <button
            type="button"
            className="btn-primary-sm no-print"
            onClick={() => window.print()}
          >
            <Printer size={13} />
            <span>Save as PDF</span>
          </button>
        </div>
      </div>

      <div className="resale-cert-facts">
        <div className="passport-kpi">
          <span className="stat-label">Trust Score (Measured)</span>
          <span className="passport-kpi-num">
            {facts.trust_score != null ? `${facts.trust_score} / 100` : '—'}
          </span>
        </div>
        <div className="passport-kpi">
          <span className="stat-label">Health &amp; RUL (Estimated)</span>
          <span className="passport-kpi-num">
            {facts.health_score != null ? `${facts.health_score}/100` : '—'} ·{' '}
            {facts.rul_months != null ? `~${facts.rul_months}m` : '—'}
          </span>
        </div>
        <div className="passport-kpi">
          <span className="stat-label">Tamper History</span>
          <span className="passport-kpi-num" style={{ fontSize: 15 }}>
            {facts.tamper_history.verified_change === 0 ? (
              <span style={{ display: 'inline-flex', alignItems: 'center', gap: 6, color: 'var(--success)' }}>
                <CheckCircle2 size={15} /> {facts.tamper_history.total} Event(s), 0 Alterations
              </span>
            ) : (
              <span style={{ display: 'inline-flex', alignItems: 'center', gap: 6, color: 'var(--warning)' }}>
                <AlertTriangle size={15} /> {facts.tamper_history.verified_change} Hardware Alteration(s)
              </span>
            )}
          </span>
        </div>
      </div>

      <div className="plain-verdict-box" style={{ marginBottom: 0 }}>
        <div className="plain-verdict-top">
          <strong style={{ fontSize: 13 }}>Listing Summary</strong>
          <span className="badge badge-muted">Verification: {facts.verification_status.replace(/_/g, ' ')}</span>
        </div>
        <p className="plain-verdict-text">{listing_description}</p>
      </div>

      {facts.verified_upgrades.length > 0 && (
        <div>
          <div className="sub-section-label">Verified Service &amp; Upgrade Records</div>
          <div className="timeline-list">
            {facts.verified_upgrades.map((u, idx) => (
              <div key={idx} className="timeline-item">
                <div className="timeline-top">
                  <strong>{u.title || 'Verified Service'}</strong>
                  <span className="badge badge-success">Verified</span>
                </div>
                <div className="timeline-meta">
                  {u.component && <span>{u.component.toUpperCase()}</span>}
                  {u.new_value && <span>· {u.new_value}</span>}
                  {u.verified_at && <span>· {new Date(u.verified_at).toLocaleDateString()}</span>}
                </div>
              </div>
            ))}
          </div>
        </div>
      )}

      <QrCodeCard deviceId={deviceId} compact />
    </div>
  );
}
