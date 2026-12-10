// src/components/DeviceOverview.tsx
import { Cpu, Calendar, Tag } from 'lucide-react';
import type { Device } from '../types';

interface Props {
  device: Device;
}

function fmt(v: unknown, fallback = '—'): string {
  if (v === null || v === undefined || v === '' || v === 'Unknown') return fallback;
  return String(v);
}

export function DeviceOverview({ device }: Props) {
  const snap = device.baseline_snapshot ?? {};
  const cpu  = snap.cpu ?? {};
  const os   = snap.os  ?? {};

  const createdDate = device.created_at
    ? new Date(device.created_at).toLocaleDateString('en-GB', {
        day: '2-digit', month: 'short', year: 'numeric',
      })
    : '—';

  const deviceIdShort = device.device_id
    ? `${device.device_id.slice(0, 12)}…${device.device_id.slice(-4)}`
    : '—';

  return (
    <div className="card">
      <div className="card-header">
        <div className="device-name">{fmt(device.nickname, 'Unnamed Device')}</div>
        <div className="device-id">
          <Tag size={12} />
          {deviceIdShort}
        </div>
      </div>

      <div className="info-grid">
        <div className="info-item">
          <Cpu size={14} className="info-icon" />
          <span className="info-label">CPU</span>
          <span className="info-value">{fmt(cpu.model)}</span>
        </div>
        <div className="info-item">
          <span className="info-label">OS</span>
          <span className="info-value">
            {fmt(os.name)} {fmt(os.release, '')}
          </span>
        </div>
        <div className="info-item">
          <span className="info-label">Hostname</span>
          <span className="info-value">{fmt(os.hostname)}</span>
        </div>
        <div className="info-item">
          <Calendar size={14} className="info-icon" />
          <span className="info-label">Registered</span>
          <span className="info-value">{createdDate}</span>
        </div>
      </div>
    </div>
  );
}
