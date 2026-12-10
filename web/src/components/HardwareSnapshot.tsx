// src/components/HardwareSnapshot.tsx
import { Cpu, MemoryStick, HardDrive, Monitor, Battery, CircuitBoard, Zap } from 'lucide-react';
import type { HardwareSnapshot as HardwareSnapshotType } from '../types';

interface Props {
  snapshot: HardwareSnapshotType;
}

function val(v: unknown, suffix = '', fallback = '—'): string {
  if (v === null || v === undefined || v === '' || v === 'Unknown') return fallback;
  return `${v}${suffix}`;
}

function Row({ label, value }: { label: string; value: string }) {
  return (
    <div className="hw-row">
      <span className="hw-label">{label}</span>
      <span className="hw-value">{value}</span>
    </div>
  );
}

function Section({
  icon,
  title,
  children,
}: {
  icon: React.ReactNode;
  title: string;
  children: React.ReactNode;
}) {
  return (
    <div className="hw-section">
      <div className="hw-section-header">
        <span className="hw-section-icon">{icon}</span>
        <span className="hw-section-title">{title}</span>
      </div>
      <div className="hw-section-body">{children}</div>
    </div>
  );
}

export function HardwareSnapshot({ snapshot }: Props) {
  const cpu  = snapshot.cpu  ?? {};
  const os   = snapshot.os   ?? {};
  const ram  = Array.isArray(snapshot.ram) ? snapshot.ram[0] : undefined;
  const disks = Array.isArray(snapshot.disks) ? snapshot.disks[0] : undefined;
  const gpu  = snapshot.gpu  ?? {};
  const mb   = snapshot.motherboard ?? {};
  const bios = snapshot.bios ?? {};
  const batt = snapshot.battery ?? {};
  const temp = snapshot.cpu_temperature_c;

  const ramSummary = ram?.summary ?? {};
  const modules    = ram?.modules ?? [];
  const partitions = disks?.partitions ?? [];
  const physDrives = disks?.physical_drives ?? [];

  return (
    <div className="card">
      <div className="section-label mb-4">Hardware Snapshot</div>

      <div className="hw-grid">
        {/* CPU */}
        <Section icon={<Cpu size={14} />} title="CPU">
          <Row label="Model"    value={val(cpu.model)} />
          <Row label="Cores"    value={cpu.physical_cores ? `${cpu.physical_cores}P / ${cpu.logical_cores ?? '?'}L` : '—'} />
          <Row label="Max Freq" value={val(cpu.max_freq_mhz, ' MHz')} />
          <Row label="Usage"    value={val(cpu.utilization_pct, '%')} />
          {temp !== null && temp !== undefined && (
            <Row label="Temp" value={`${temp} °C`} />
          )}
        </Section>

        {/* RAM */}
        <Section icon={<MemoryStick size={14} />} title="RAM">
          <Row label="Total"     value={val(ramSummary.total_gb,     ' GB')} />
          <Row label="Used"      value={val(ramSummary.used_gb,      ' GB')} />
          <Row label="Available" value={val(ramSummary.available_gb, ' GB')} />
          {modules.length > 0 && (
            <Row label="Modules" value={`${modules.length} slot(s)`} />
          )}
          {modules[0]?.speed_mhz && (
            <Row label="Speed" value={`${modules[0].speed_mhz} MHz`} />
          )}
        </Section>

        {/* Storage */}
        <Section icon={<HardDrive size={14} />} title="Storage">
          {physDrives.length > 0 ? (
            physDrives.map((d, i) => (
              <Row key={i} label={`Drive ${i + 1}`} value={`${val(d.model)} · ${val(d.size_gb, ' GB')}`} />
            ))
          ) : (
            <Row label="Drive" value="—" />
          )}
          {partitions.map((p, i) => (
            <Row
              key={i}
              label={p.mountpoint ?? `Partition ${i + 1}`}
              value={p.total_gb ? `${p.used_gb ?? '?'} / ${p.total_gb} GB (${p.percent ?? '?'}%)` : '—'}
            />
          ))}
        </Section>

        {/* GPU */}
        <Section icon={<Monitor size={14} />} title="GPU">
          <Row label="Model"  value={val(gpu.name)} />
          <Row label="VRAM"   value={val(gpu.vram_gb, ' GB')} />
          <Row label="Driver" value={val(gpu.driver_version)} />
        </Section>

        {/* Battery */}
        <Section icon={<Battery size={14} />} title="Battery">
          {batt.available === false ? (
            <Row label="Status" value="Not detected" />
          ) : (
            <>
              <Row label="Charge"  value={val(batt.percent, '%')} />
              <Row label="Health"  value={val(batt.health_pct, '%')} />
              <Row label="Cycles"  value={val(batt.cycle_count)} />
              <Row label="Status"  value={val(batt.status)} />
              <Row label="Plugged" value={batt.plugged === true ? 'Yes' : batt.plugged === false ? 'No' : '—'} />
            </>
          )}
        </Section>

        {/* Motherboard */}
        <Section icon={<CircuitBoard size={14} />} title="Motherboard">
          <Row label="Manufacturer" value={val(mb.manufacturer)} />
          <Row label="Product"      value={val(mb.product)} />
          <Row label="Version"      value={val(mb.version)} />
        </Section>

        {/* BIOS */}
        <Section icon={<Zap size={14} />} title="BIOS">
          <Row label="Manufacturer" value={val(bios.manufacturer)} />
          <Row label="Version"      value={val(bios.version)} />
          <Row label="Released"     value={val(bios.release_date)} />
        </Section>

        {/* OS */}
        <Section icon={<Cpu size={14} />} title="Operating System">
          <Row label="Name"    value={val(os.name)} />
          <Row label="Release" value={val(os.release)} />
          <Row label="Arch"    value={val(os.architecture)} />
        </Section>
      </div>
    </div>
  );
}
