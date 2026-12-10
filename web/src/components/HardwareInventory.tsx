// src/components/HardwareInventory.tsx
import {
  CircuitBoard,
  Zap,
  Shield,
  Cpu,
  MemoryStick,
  Monitor,
  HardDrive,
  Wifi,
  Usb,
  Laptop,
  BatteryCharging,
  Bluetooth,
  Volume2,
  Cable,
} from 'lucide-react';
import type { HardwareSnapshot } from '../types';

interface Props {
  hw: HardwareSnapshot;
}

function val(v: unknown, suffix = '', fallback = '—'): string {
  if (v === null || v === undefined || v === '' || v === 'Unknown') return fallback;
  return `${v}${suffix}`;
}

function fmtNum(v: number | null | undefined, unit = '', dec = 1): string {
  if (v === null || v === undefined) return '—';
  return `${Number(v).toFixed(dec)}${unit}`;
}

function Stat({ label, value, sub }: { label: string; value: string | number; sub?: string }) {
  return (
    <div className="stat-item">
      <div className="stat-label">{label}</div>
      <div className="stat-value">{value}</div>
      {sub && <div className="stat-sub" style={{ color: 'var(--text-muted)' }}>{sub}</div>}
    </div>
  );
}

export function HardwareInventory({ hw }: Props) {
  const ram = hw.ram?.[0];
  const disk = hw.disks?.[0];
  const allGpus = hw.gpus && hw.gpus.length > 0 ? hw.gpus : hw.gpu ? [hw.gpu] : [];
  const monitors = hw.monitors || [];
  // Filter out legacy pre-upgrade Bluetooth entries from older snapshots so Connected Bluetooth only shows live connected devices
  const peripherals = (hw.peripherals || []).filter(
    (p) => (p.category || '').toLowerCase() !== 'bluetooth'
  );
  const adapters = hw.network_adapters || [];
  const physicalNics = adapters.filter((a) => a.physical);
  const connectedWifi = hw.wifi_connections ?? [];
  const fallbackActiveWifi =
    hw.wifi_connections === undefined
      ? adapters.filter(
          (a) => a.physical && a.is_up && (a.name || '').toLowerCase().includes('wi-fi')
        )
      : [];
  const connectedBt = hw.bluetooth_connections ?? [];
  const btRadios = hw.bluetooth_radios ?? [];
  const wiredConnections =
    hw.wired_connections ??
    adapters.filter(
      (a) => a.physical && a.is_up && !(a.name || '').toLowerCase().includes('wi-fi')
    );
  const audioDevices = hw.audio_devices || [];
  const expansionSlots = hw.expansion_slots || [];
  const ports = hw.ports || [];
  const batt = hw.battery;
  const sec = hw.security || {};

  return (
    <div className="dash">
      {/* Motherboard, Chassis, BIOS & Security */}
      <div className="dash-row">
        <div className="card">
          <div className="section-header">
            <span className="section-icon"><CircuitBoard size={16} /></span>
            <span>Motherboard, Chassis & System</span>
          </div>
          <div className="detail-grid">
            <Stat label="Manufacturer" value={val(hw.motherboard?.system_manufacturer || hw.motherboard?.manufacturer)} />
            <Stat label="System Model" value={val(hw.motherboard?.system_model)} />
            <Stat label="Product Board" value={val(hw.motherboard?.product)} />
            <Stat label="Board Serial" value={val(hw.motherboard?.serial)} />
            <Stat label="Chassis Type" value={val(hw.chassis?.chassis_type)} />
            <Stat label="System Family" value={val(hw.motherboard?.system_family)} />
            <Stat label="Board Version" value={val(hw.motherboard?.version)} />
            <Stat label="System SKU" value={val(hw.motherboard?.system_sku)} />
          </div>
        </div>

        <div className="card">
          <div className="section-header">
            <span className="section-icon"><Zap size={16} /></span>
            <span>BIOS & Security Hardware</span>
          </div>
          <div className="detail-grid">
            <Stat label="BIOS Vendor" value={val(hw.bios?.manufacturer)} />
            <Stat label="BIOS Version" value={val(hw.bios?.version)} />
            <Stat label="Release Date" value={val(hw.bios?.release_date)} />
            <Stat label="SMBIOS" value={val(hw.bios?.smbios_version)} />
            <Stat
              label="TPM Hardware"
              value={
                sec.tpm_present === true
                  ? `Present (v${sec.tpm_version || '?'})`
                  : sec.tpm_present === false
                    ? 'Not Present / Disabled'
                    : 'Unavailable'
              }
              sub={sec.tpm_interface ? `Interface: ${sec.tpm_interface}` : undefined}
            />
            <Stat
              label="UEFI Secure Boot"
              value={
                sec.secure_boot_enabled === true
                  ? 'Enabled'
                  : sec.secure_boot_enabled === false
                    ? 'Disabled'
                    : 'Unavailable'
              }
            />
          </div>
        </div>
      </div>

      {/* Operating System */}
      <div className="card card-full">
        <div className="section-header">
          <span className="section-icon"><Laptop size={16} /></span>
          <span>Operating System & Runtime</span>
        </div>
        <div className="detail-grid">
          <Stat label="Edition" value={val(hw.os?.edition || hw.os?.name)} />
          <Stat label="Version / Build" value={val(hw.os?.build_number || hw.os?.build)} />
          <Stat label="Architecture" value={val(hw.os?.architecture)} />
          <Stat label="Hostname" value={val(hw.os?.hostname)} />
          <Stat label="OS Install Date" value={val(hw.os?.install_date)} />
          <Stat label="System Uptime" value={val(hw.uptime?.uptime_str)} sub={hw.uptime?.boot_time ? `Boot: ${hw.uptime.boot_time}` : undefined} />
        </div>
      </div>

      {/* CPU */}
      <div className="card card-full">
        <div className="section-header">
          <span className="section-icon"><Cpu size={16} /></span>
          <span>Processor (CPU)</span>
        </div>
        <div className="detail-grid">
          <Stat label="Model" value={val(hw.cpu?.model)} />
          <Stat label="Manufacturer" value={val(hw.cpu?.manufacturer)} />
          <Stat
            label="Cores / Threads"
            value={hw.cpu?.physical_cores ? `${hw.cpu.physical_cores}C / ${hw.cpu.logical_cores ?? '?'}T` : '—'}
          />
          <Stat label="Current Freq" value={val(hw.cpu?.current_freq_mhz, ' MHz')} />
          <Stat label="Max Freq" value={val(hw.cpu?.max_freq_mhz, ' MHz')} />
          <Stat label="Utilization" value={fmtNum(hw.cpu?.utilization_pct, '%', 0)} />
          <Stat label="Socket" value={val(hw.cpu?.socket)} />
          <Stat label="L2 / L3 Cache" value={`${val(hw.cpu?.l2_cache_kb, ' KB')} / ${hw.cpu?.l3_cache_kb ? `${Math.round(hw.cpu.l3_cache_kb / 1024)} MB` : '—'}`} />
          <Stat
            label="Virtualization"
            value={
              hw.cpu?.virtualization_enabled === true
                ? 'Enabled'
                : hw.cpu?.virtualization_enabled === false
                  ? 'Disabled in Firmware'
                  : '—'
            }
          />
          <Stat label="Processor ID" value={val(hw.cpu?.processor_id)} />
        </div>
      </div>

      {/* RAM */}
      <div className="card card-full">
        <div className="section-header">
          <span className="section-icon"><MemoryStick size={16} /></span>
          <span>Memory (RAM)</span>
        </div>
        <div className="detail-grid">
          <Stat label="Installed RAM" value={fmtNum(ram?.summary?.installed_gb, ' GB')} />
          <Stat label="Usable RAM" value={fmtNum(ram?.summary?.total_gb, ' GB')} />
          <Stat label="Used / Available" value={`${fmtNum(ram?.summary?.used_gb, ' GB')} / ${fmtNum(ram?.summary?.available_gb, ' GB')}`} />
          <Stat label="Swap / Pagefile" value={ram?.summary?.swap_total_gb ? `${fmtNum(ram.summary.swap_used_gb, ' GB')} / ${fmtNum(ram.summary.swap_total_gb, ' GB')}` : '—'} />
          <Stat
            label="Memory Slots"
            value={
              ram?.summary?.slots_total != null
                ? `${ram.summary.slots_used ?? '?'} Used · ${ram.summary.slots_available ?? '?'} Free (${ram.summary.slots_total} Total)`
                : '—'
            }
          />
          <Stat label="Max Capacity" value={ram?.summary?.max_capacity_gb ? `${ram.summary.max_capacity_gb} GB` : '—'} />
        </div>

        {ram?.modules && ram.modules.length > 0 && (
          <div style={{ marginTop: 18, overflowX: 'auto' }}>
            <div className="sub-section-label">Physical Memory Modules</div>
            <div className="modules-table">
              <div className="modules-table-hdr">
                <span>Slot</span>
                <span>Capacity</span>
                <span>Type</span>
                <span>Speed</span>
                <span>Manufacturer / Voltage</span>
                <span>Part / Serial</span>
              </div>
              {ram.modules.map((m, i) => (
                <div key={i} className="modules-table-row">
                  <span className="mono-val">
                    {val(m.locator, '', `Slot ${i + 1}`)}
                    {m.bank_label ? ` (${m.bank_label})` : ''}
                  </span>
                  <span>{fmtNum(m.capacity_gb, ' GB')}</span>
                  <span>{val(m.type)} ({val(m.form_factor)})</span>
                  <span>
                    {val(m.speed_mhz, ' MHz')}
                    {m.rated_speed_mhz && m.rated_speed_mhz !== m.speed_mhz ? ` (Rated ${m.rated_speed_mhz})` : ''}
                  </span>
                  <span>
                    {val(m.manufacturer)}
                    {m.configured_voltage_v ? ` · ${m.configured_voltage_v}V` : ''}
                  </span>
                  <span className="mono-val">{val(m.part_number)} {m.serial_number ? `· ${m.serial_number}` : ''}</span>
                </div>
              ))}
            </div>
          </div>
        )}
      </div>

      {/* GPUs */}
      <div className="card card-full">
        <div className="section-header">
          <span className="section-icon"><Monitor size={16} /></span>
          <span>Graphics Controllers ({allGpus.length})</span>
        </div>
        {allGpus.length === 0 ? (
          <p className="text-muted-sm">No GPU details reported.</p>
        ) : (
          allGpus.map((gpu, i) => (
            <div key={i} className="gpu-entry">
              <div className="gpu-entry-header">
                <div className="gpu-index">GPU {i + 1}: {val(gpu.name)}</div>
                <span className={`badge ${gpu.type === 'discrete' ? 'badge-purple' : 'badge-muted'}`}>
                  {gpu.type === 'discrete' ? 'Discrete' : 'Integrated'}
                </span>
              </div>
              <div className="detail-grid" style={{ marginTop: 10 }}>
                <Stat label="VRAM" value={gpu.vram_gb ? `${gpu.vram_gb} GB` : 'Shared / Unknown'} />
                <Stat label="Video Processor" value={val(gpu.video_processor)} />
                <Stat label="Driver Version" value={val(gpu.driver_version)} sub={gpu.driver_date ? `Date: ${gpu.driver_date}` : undefined} />
                <Stat label="Resolution" value={val(gpu.resolution)} />
                <Stat label="Refresh Rate" value={val(gpu.refresh_rate_hz, ' Hz')} />
                <Stat label="Status" value={val(gpu.status)} />
                {gpu.temperature_c != null && <Stat label="Temperature" value={`${gpu.temperature_c} °C`} />}
              </div>
              {i < allGpus.length - 1 && <hr className="entry-divider" />}
            </div>
          ))
        )}
      </div>

      {/* Storage & Battery */}
      <div className="card card-full">
        <div className="section-header">
          <span className="section-icon"><HardDrive size={16} /></span>
          <span>Storage Devices & SMART Health</span>
        </div>
        {disk?.physical_drives && disk.physical_drives.length > 0 ? (
          <div className="detail-grid" style={{ marginBottom: 16 }}>
            {disk.physical_drives.map((d, i) => {
              const smart = disk.smart_drives?.[i];
              return (
                <div key={i} className="phys-drive-card">
                  <div className="phys-drive-name">{val(d.model)}</div>
                  <div className="phys-drive-meta">
                    <span>Size: {fmtNum(d.size_gb, ' GB')}</span>
                    <span>Media: {val(smart?.media_type || d.media_type)}</span>
                    <span>Bus: {val(smart?.bus_type || d.interface)}</span>
                    <span>Health: {val(smart?.health_status || d.status)}</span>
                    {d.firmware && <span>FW: {d.firmware}</span>}
                    {smart?.power_on_hours != null && <span>Power-On: {smart.power_on_hours}h</span>}
                    {smart?.wear_pct != null && <span>Wear: {smart.wear_pct}%</span>}
                    {smart?.temperature_c != null && <span>Temp: {smart.temperature_c}°C</span>}
                  </div>
                  {d.serial && <div className="phys-drive-serial">S/N: {d.serial}</div>}
                </div>
              );
            })}
          </div>
        ) : (
          <p className="text-muted-sm">No physical drives reported.</p>
        )}

        {disk?.partitions && disk.partitions.length > 0 && (
          <div>
            <div className="sub-section-label">Mounted Volumes</div>
            {disk.partitions.map((p, i) => (
              <div key={i} className="volume-row">
                <div className="volume-info">
                  <span className="volume-mount">{p.volume_name || p.mountpoint} ({p.mountpoint})</span>
                  <span className="volume-fs">{val(p.filesystem)}</span>
                </div>
                <div className="progress-track">
                  <div
                    className="progress-fill"
                    style={{
                      width: `${Math.min(100, p.percent || 0)}%`,
                      background: (p.percent || 0) > 85 ? 'var(--danger)' : (p.percent || 0) > 70 ? 'var(--warning)' : 'var(--accent)',
                    }}
                  />
                </div>
                <div className="volume-sizes">
                  <span>{fmtNum(p.used_gb, ' GB')} used ({p.percent ?? 0}%)</span>
                  <span>{fmtNum(p.free_gb, ' GB')} free / {fmtNum(p.total_gb, ' GB')}</span>
                </div>
              </div>
            ))}
          </div>
        )}
      </div>

      {/* Battery & Audio Hardware */}
      <div className="dash-row">
        <div className="card">
          <div className="section-header">
            <span className="section-icon"><BatteryCharging size={16} /></span>
            <span>Battery & Power Hardware</span>
          </div>
          {!batt || batt.available === false ? (
            <p className="text-muted-sm">No internal battery detected (Desktop / AC powered).</p>
          ) : (
            <div className="detail-grid">
              <Stat label="Model / Name" value={val(batt.manufacturer)} />
              <Stat label="Chemistry" value={val(batt.chemistry)} />
              <Stat label="Battery Health" value={fmtNum(batt.health_pct, '%')} />
              <Stat label="Cycle Count" value={val(batt.cycle_count)} />
              <Stat label="Current Charge" value={fmtNum(batt.percent, '%', 0)} sub={batt.status || undefined} />
              <Stat
                label="Capacity (Full / Design)"
                value={
                  batt.full_charge_capacity_mwh || batt.design_capacity_mwh
                    ? `${batt.full_charge_capacity_mwh ?? '?'} / ${batt.design_capacity_mwh ?? '?'} mWh`
                    : '—'
                }
              />
            </div>
          )}
        </div>

        <div className="card">
          <div className="section-header">
            <span className="section-icon"><Volume2 size={16} /></span>
            <span>Audio Controllers ({audioDevices.length})</span>
          </div>
          {audioDevices.length === 0 ? (
            <p className="text-muted-sm">No audio controllers reported.</p>
          ) : (
            <div className="timeline-list">
              {audioDevices.map((a, i) => (
                <div key={i} className="timeline-item">
                  <div className="timeline-top">
                    <strong>{a.name}</strong>
                    <span className={`badge ${a.kind === 'Hardware' ? 'badge-info' : 'badge-muted'}`}>
                      {a.kind || 'Audio'}
                    </span>
                  </div>
                  <div className="timeline-meta">
                    {a.manufacturer && <span>Mfg: {a.manufacturer} · </span>}
                    <span>Status: {val(a.status)}</span>
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      </div>

      {/* Currently Connected Wi-Fi, Bluetooth & Wired Connections Only */}
      <div className="dash-row">
        <div className="card">
          <div className="section-header">
            <span className="section-icon"><Wifi size={16} /></span>
            <span>Active Wi-Fi & Wired Connections (Connected Only)</span>
          </div>

          {connectedWifi.length === 0 && fallbackActiveWifi.length === 0 && wiredConnections.length === 0 ? (
            <p className="text-muted-sm">No Wi-Fi or wired network is currently connected.</p>
          ) : (
            <div className="timeline-list">
              {connectedWifi.map((w, i) => (
                <div key={`w-${i}`} className="timeline-item">
                  <div className="timeline-top">
                    <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
                      <span className="dot dot-green" />
                      <strong>Wi-Fi: {w.ssid || w.interface_name || 'Connected'}</strong>
                    </div>
                    <span className="badge badge-success">
                      {w.signal_pct != null ? `${w.signal_pct}% Signal` : 'Connected'}
                    </span>
                  </div>
                  <div className="timeline-meta">
                    {w.adapter && <span>{w.adapter} · </span>}
                    {w.band && <span>{w.band}</span>}
                    {w.channel && <span> · Ch {w.channel}</span>}
                    {w.radio_type && <span> · {w.radio_type}</span>}
                    {w.authentication && <span> · {w.authentication}</span>}
                  </div>
                  <div className="timeline-meta">
                    {w.rx_mbps != null && <span>Link: {w.rx_mbps}/{w.tx_mbps ?? w.rx_mbps} Mbps · </span>}
                    {w.ipv4 && <span>IP: {w.ipv4} · </span>}
                    {w.mac && <span className="mono-val">{w.mac}</span>}
                  </div>
                </div>
              ))}

              {fallbackActiveWifi.map((a, i) => (
                <div key={`fw-${i}`} className="timeline-item">
                  <div className="timeline-top">
                    <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
                      <span className="dot dot-green" />
                      <strong>{a.name}</strong>
                    </div>
                    <span className="badge badge-success">Connected</span>
                  </div>
                  <div className="timeline-meta">
                    {a.description && <span>{a.description} · </span>}
                    {a.ipv4 && <span>IP: {a.ipv4} · </span>}
                    {a.mac && <span className="mono-val">{a.mac}</span>}
                  </div>
                </div>
              ))}

              {wiredConnections.map((c, i) => (
                <div key={`eth-${i}`} className="timeline-item">
                  <div className="timeline-top">
                    <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
                      <span className="dot dot-green" />
                      <strong>Wired: {c.name || 'Ethernet'}</strong>
                    </div>
                    <span className="badge badge-success">
                      {c.speed_mb ? `${c.speed_mb} Mbps` : 'Connected'}
                    </span>
                  </div>
                  <div className="timeline-meta">
                    {c.description && <span>{c.description} · </span>}
                    {c.ipv4 && <span>IP: {c.ipv4} · </span>}
                    {c.mac && <span className="mono-val">{c.mac}</span>}
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>

        <div className="card">
          <div className="section-header">
            <span className="section-icon"><Bluetooth size={16} /></span>
            <span>Active Bluetooth Connections ({connectedBt.length})</span>
          </div>
          {connectedBt.length === 0 ? (
            <p className="text-muted-sm">No Bluetooth devices are currently connected.</p>
          ) : (
            <div className="timeline-list">
              {connectedBt.map((b, i) => (
                <div key={i} className="timeline-item">
                  <div className="timeline-top">
                    <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
                      <span className="dot dot-green" />
                      <strong>{b.name}</strong>
                    </div>
                    <span className="badge badge-success">Connected</span>
                  </div>
                  <div className="timeline-meta">
                    {b.manufacturer && <span>{b.manufacturer} · </span>}
                    {b.address && <span className="mono-val">{b.address} · </span>}
                    <span>Status: {val(b.status)}</span>
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      </div>

      {/* Displays & Physical Hardware Connections / Ports / Slots */}
      <div className="dash-row">
        <div className="card">
          <div className="section-header">
            <span className="section-icon"><Monitor size={16} /></span>
            <span>Connected Displays ({monitors.length})</span>
          </div>
          {monitors.length === 0 ? (
            <p className="text-muted-sm">No monitors reported.</p>
          ) : (
            <div className="timeline-list">
              {monitors.map((m, i) => (
                <div key={i} className="timeline-item">
                  <div className="timeline-top">
                    <strong>{val(m.name)}</strong>
                    <span className="badge badge-info">{val(m.status)}</span>
                  </div>
                  <div className="timeline-meta">
                    {m.manufacturer && <span>Mfg: {m.manufacturer}</span>}
                    {m.resolution && <span>· {m.resolution}</span>}
                    {m.year && <span>· {m.year}</span>}
                    {m.serial_number && <span className="mono-val">· S/N: {m.serial_number}</span>}
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>

        <div className="card">
          <div className="section-header">
            <span className="section-icon"><Cable size={16} /></span>
            <span>Wireless & Network Hardware Controllers</span>
          </div>
          {physicalNics.length === 0 && btRadios.length === 0 ? (
            <p className="text-muted-sm">No physical network or Bluetooth controllers reported.</p>
          ) : (
            <div className="timeline-list">
              {physicalNics.map((a, i) => (
                <div key={`nic-${i}`} className="timeline-item">
                  <div className="timeline-top">
                    <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
                      <span className={`dot ${a.is_up ? 'dot-green' : 'dot-red'}`} />
                      <strong>{a.description || a.name}</strong>
                    </div>
                    <span className={`badge ${a.is_up ? 'badge-success' : 'badge-muted'}`}>
                      {a.is_up ? 'Connected' : 'Disconnected'}
                    </span>
                  </div>
                  <div className="timeline-meta">
                    <span>Interface: {a.name}</span>
                    {a.media_type && <span> · {a.media_type}</span>}
                    {a.mac && <span className="mono-val"> · {a.mac}</span>}
                  </div>
                </div>
              ))}

              {btRadios.map((r, i) => (
                <div key={`btr-${i}`} className="timeline-item">
                  <div className="timeline-top">
                    <strong>{r.name}</strong>
                    <span className="badge badge-info">Bluetooth Radio</span>
                  </div>
                  <div className="timeline-meta">
                    {r.manufacturer && <span>{r.manufacturer} · </span>}
                    <span>Status: {val(r.status)}</span>
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      </div>

      {/* Hardware Connections: Peripherals, Physical Ports & Expansion Slots */}
      <div className="card card-full">
        <div className="section-header">
          <span className="section-icon"><Usb size={16} /></span>
          <span>Hardware Connections, Ports & Attached Devices ({peripherals.length})</span>
        </div>

        {peripherals.length === 0 ? (
          <p className="text-muted-sm">No physical peripherals or hardware devices reported.</p>
        ) : (
          <div className="detail-grid">
            {peripherals.map((p, i) => (
              <div key={i} className="net-adapter-card">
                <div className="net-adapter-name">{p.name}</div>
                <div className="net-adapter-meta">
                  <span className="badge badge-muted">{p.category}</span>
                  {p.manufacturer && <span>{p.manufacturer}</span>}
                  <span>{p.status}</span>
                </div>
              </div>
            ))}
          </div>
        )}

        {(ports.length > 0 || expansionSlots.length > 0) && (
          <div className="dash-row" style={{ marginTop: 18 }}>
            {ports.length > 0 && (
              <div>
                <div className="sub-section-label">Board Port Connectors</div>
                <div style={{ display: 'flex', flexWrap: 'wrap', gap: 6 }}>
                  {ports.map((p, i) => (
                    <span key={i} className="badge badge-muted">
                      {p.name}{p.count > 1 ? ` ×${p.count}` : ''}
                    </span>
                  ))}
                </div>
              </div>
            )}

            {expansionSlots.length > 0 && (
              <div>
                <div className="sub-section-label">Expansion / M.2 / PCIe Slots</div>
                <div style={{ display: 'flex', flexWrap: 'wrap', gap: 6 }}>
                  {expansionSlots.map((s, i) => (
                    <span key={i} className={`badge ${s.usage === 'In Use' ? 'badge-info' : 'badge-muted'}`}>
                      {s.designation}: {s.usage || 'Unknown'}
                    </span>
                  ))}
                </div>
              </div>
            )}
          </div>
        )}
      </div>

      <div className="privacy-pill">
        <Shield size={13} />
        <span>All specifications above are collected directly from OS hardware interfaces. Unavailable fields display "—".</span>
      </div>
    </div>
  );
}
