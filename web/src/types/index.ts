// src/types/index.ts

export type UserRole =
  | 'manufacturer'
  | 'owner'
  | 'service_center'
  | 'refurbisher'
  | 'buyer'
  | 'recycler';

export interface UserProfile {
  id: string;
  email: string;
  full_name?: string | null;
  role: UserRole;
  requested_role?: UserRole | null;
  role_status?: 'approved' | 'pending' | 'rejected' | string;
  organization?: string | null;
  user_code?: string | null;
  phone?: string | null;
  locality?: string | null;
  created_at: string;
}

export interface DeviceOwnerInfo {
  id: string;
  email: string;
  full_name?: string | null;
  phone?: string | null;
  locality?: string | null;
  user_code?: string | null;
  role?: string;
}

export interface Device {
  id: string;
  device_id: string;
  nickname: string;
  baseline_snapshot: HardwareSnapshot;
  original_hardware?: HardwareSnapshot;
  owner_id?: string | null;
  manufacturer_id?: string | null;
  manufacturer_name?: string | null;
  brand?: string | null;
  model_name?: string | null;
  serial_number?: string | null;
  manufacturing_date?: string | null;
  manufacturing_location?: string | null;
  warranty_months?: number | null;
  warranty_expiry?: string | null;
  warranty_terms?: string | null;
  verification_status?: 'verified' | 'hardware_modified' | 'tamper_alert' | 'verification_pending' | 'not_registered' | 'unverified_changes' | string;
  lifecycle_stage?: 'manufactured' | 'active' | 'in_repair' | 'refurbished' | 'recycled' | string;
  last_scan_at?: string | null;
  created_at: string;
  updated_at?: string;
}

export interface HardwareSnapshot {
  os?: OsInfo;
  cpu?: CpuInfo;
  ram?: RamEntry[];
  disks?: DiskEntry[];
  gpu?: GpuInfo;
  gpus?: GpuInfo[];
  motherboard?: MotherboardInfo;
  chassis?: ChassisInfo;
  bios?: BiosInfo;
  battery?: BatteryInfo;
  audio_devices?: AudioDeviceInfo[];
  monitors?: MonitorInfo[];
  peripherals?: PeripheralInfo[];
  security?: SecurityInfo;
  cpu_temperature_c?: number | null;
  network_adapters?: NetworkAdapter[];
  wifi_connections?: WifiConnection[];
  bluetooth_connections?: BluetoothConnection[];
  bluetooth_radios?: BluetoothRadio[];
  wired_connections?: WiredConnection[];
  expansion_slots?: ExpansionSlot[];
  ports?: PortConnector[];
  network_io?: NetworkIO;
  uptime?: UptimeInfo;
  timestamp?: string;
}

export interface OsInfo {
  name?: string;
  version?: string;
  release?: string;
  architecture?: string;
  hostname?: string;
  edition?: string | null;
  display_version?: string | null;
  build?: string | null;
  build_number?: string | null;
  install_date?: string | null;
}

export interface CpuInfo {
  model?: string;
  manufacturer?: string;
  physical_cores?: number | null;
  logical_cores?: number | null;
  max_freq_mhz?: number | null;
  min_freq_mhz?: number | null;
  current_freq_mhz?: number | null;
  utilization_pct?: number | null;
  per_core_pct?: number[] | null;
  temperature_c?: number | null;
  l2_cache_kb?: number | null;
  l3_cache_kb?: number | null;
  socket?: string | null;
  processor_id?: string | null;
  address_width_bits?: number | null;
  virtualization_enabled?: boolean | null;
}

export interface RamSummary {
  total_gb?: number | null;
  installed_gb?: number | null;
  available_gb?: number | null;
  used_gb?: number | null;
  percent?: number | null;
  swap_total_gb?: number | null;
  swap_used_gb?: number | null;
  slots_total?: number | null;
  slots_used?: number | null;
  slots_available?: number | null;
  max_capacity_gb?: number | null;
}

export interface RamModule {
  locator?: string;
  bank_label?: string | null;
  capacity_gb?: number | null;
  speed_mhz?: number | string | null;
  rated_speed_mhz?: number | string | null;
  manufacturer?: string;
  part_number?: string | null;
  serial_number?: string | null;
  type?: string;
  form_factor?: string;
  configured_voltage_v?: number | null;
}

export interface RamEntry {
  summary?: RamSummary;
  modules?: RamModule[];
}

export interface DiskPartition {
  device?: string;
  mountpoint?: string;
  volume_name?: string | null;
  filesystem?: string;
  total_gb?: number | null;
  used_gb?: number | null;
  free_gb?: number | null;
  percent?: number | null;
}

export interface PhysicalDrive {
  model?: string;
  size_gb?: number | null;
  serial?: string | null;
  media_type?: string | null;
  interface?: string | null;
  firmware?: string | null;
  status?: string | null;
}

export interface SmartDrive {
  name?: string;
  serial?: string | null;
  media_type?: string | null;
  health_status?: string;
  operational_status?: string | null;
  size_gb?: number | null;
  bus_type?: string | null;
  temperature_c?: number | null;
  wear_pct?: number | null;
  power_on_hours?: number | null;
  read_errors?: number | null;
}

export interface DiskEntry {
  partitions?: DiskPartition[];
  physical_drives?: PhysicalDrive[];
  smart_drives?: SmartDrive[];
}

export interface GpuInfo {
  name?: string;
  manufacturer?: string | null;
  type?: 'integrated' | 'discrete' | string;
  vram_gb?: number | null;
  driver_version?: string | null;
  driver_date?: string | null;
  video_processor?: string | null;
  resolution?: string | null;
  refresh_rate_hz?: number | null;
  temperature_c?: number | null;
  status?: string | null;
}

export interface MotherboardInfo {
  manufacturer?: string;
  product?: string;
  serial?: string;
  version?: string | null;
  system_model?: string | null;
  system_family?: string | null;
  system_manufacturer?: string | null;
  system_sku?: string | null;
}

export interface BiosInfo {
  manufacturer?: string;
  version?: string;
  release_date?: string | null;
  serial?: string;
  smbios_major?: number | null;
  smbios_minor?: number | null;
  smbios_version?: string | null;
}

export interface BatteryInfo {
  available?: boolean;
  percent?: number | null;
  plugged?: boolean | null;
  health_pct?: number | null;
  design_capacity_mwh?: number | null;
  full_charge_capacity_mwh?: number | null;
  cycle_count?: number | null;
  status?: string;
  time_remaining_str?: string | null;
  chemistry?: string | null;
  manufacturer?: string | null;
}

export interface MonitorInfo {
  name?: string;
  manufacturer?: string | null;
  serial_number?: string | null;
  year?: number | null;
  resolution?: string | null;
  status?: string | null;
}

export interface PeripheralInfo {
  name?: string;
  category?: string;
  manufacturer?: string | null;
  status?: string | null;
  instance_id?: string | null;
}

export interface SecurityInfo {
  tpm_present?: boolean | null;
  tpm_version?: string | null;
  tpm_interface?: string | null;
  secure_boot_enabled?: boolean | null;
}

export interface NetworkAdapter {
  name?: string;
  description?: string | null;
  media_type?: string | null;
  physical?: boolean;
  ipv4?: string | null;
  mac?: string | null;
  speed_mb?: number | null;
  is_up?: boolean | null;
}

export interface NetworkIO {
  bytes_sent_gb?: number | null;
  bytes_recv_gb?: number | null;
}

export interface ChassisInfo {
  chassis_type?: string | null;
  manufacturer?: string | null;
  serial?: string | null;
  asset_tag?: string | null;
}

export interface AudioDeviceInfo {
  name: string;
  manufacturer?: string | null;
  status?: string | null;
  kind?: 'Hardware' | 'Virtual' | string;
}

export interface WifiConnection {
  interface_name?: string;
  adapter?: string | null;
  ssid?: string | null;
  bssid?: string | null;
  band?: string | null;
  channel?: string | null;
  radio_type?: string | null;
  authentication?: string | null;
  signal_pct?: number | null;
  rx_mbps?: number | null;
  tx_mbps?: number | null;
  mac?: string | null;
  ipv4?: string | null;
  state?: string;
}

export interface BluetoothConnection {
  name: string;
  manufacturer?: string | null;
  address?: string | null;
  status?: string | null;
  instance_id?: string | null;
  connected?: boolean;
}

export interface BluetoothRadio {
  name: string;
  manufacturer?: string | null;
  status?: string | null;
}

export interface WiredConnection {
  name?: string;
  description?: string | null;
  media_type?: string | null;
  ipv4?: string | null;
  mac?: string | null;
  speed_mb?: number | null;
}

export interface ExpansionSlot {
  designation: string;
  usage?: string;
  status?: string;
}

export interface PortConnector {
  name: string;
  count: number;
}

export interface UptimeInfo {
  boot_time?: string;
  uptime_hours?: number;
  uptime_str?: string;
}

export interface Flag {
  type?: string;
  change_kind?: 'added' | 'removed' | 'replaced' | 'modified' | 'degraded' | string;
  component?: string;
  severity?: 'critical' | 'warning' | 'info';
  message?: string;
  baseline_value?: string;
  current_value?: string;
}

export interface ComponentVerification {
  component: string;
  status: 'verified' | 'modified' | 'added' | 'removed' | 'degraded' | 'unverifiable' | string;
  detail: string;
}

export interface Scan {
  id: string;
  device_id: string;
  snapshot: HardwareSnapshot;
  flags: Flag[];
  scan_type?: string;
  created_at: string;
}

export interface BreakdownItem {
  factor: string;
  points: number;
  reason: string;
}

export interface ConsistencyAnalysis {
  status?: string;
  summary?: string;
  explained_components?: string[];
  unexplained_components?: string[];
}

export interface PlainSummary {
  badge: 'verified_original' | 'authorized_upgrade' | 'needs_inspection' | string;
  summary: string;
  sentences?: string[];
  source?: string;
}

export interface AnalysisResult {
  health_status?: string;
  health_score?: number;
  summary?: string;
  plain_summary?: PlainSummary;
  maintenance_recommendations?: string[];
  suspicious_patterns?: string[];
  consistency_analysis?: ConsistencyAnalysis;
  component_verification?: ComponentVerification[];
  rul_estimate_note?: string;
  measured_metrics?: Record<string, unknown>;
  estimated_metrics?: {
    device_health_score?: number;
    rul_months?: number | null;
    confidence?: string;
  };
  generated_at?: string;
  engine?: string;
}

export interface NemotronCapabilities {
  nemotron_enabled: boolean;
  features: {
    document_extraction: boolean;
    photo_check: boolean;
    plain_summary: boolean;
    triage: boolean;
    resale_summary: boolean;
  };
}

export interface ExtractedDocumentFields {
  component: string | null;
  action: LifecycleEventType | string;
  part_description: string;
  part_serial_or_model: string;
  service_date: string;
  service_center_name: string;
  confidence: number;
  notes: string;
}

export interface TriageResult {
  summary: string;
  likely_causes: string[];
  next_inspection_steps: string[];
  draft_ticket: {
    title: string;
    description: string;
    priority: 'low' | 'medium' | 'high' | 'critical' | string;
  };
  source?: string;
}

export interface ResaleSummaryResponse {
  ok: boolean;
  facts: {
    brand: string;
    model_name: string;
    manufacturer_name: string;
    manufacturing_date?: string | null;
    verification_status: string;
    lifecycle_stage: string;
    trust_score: number | null;
    health_score: number | null;
    rul_months: number | null;
    verified_upgrades: Array<{
      title?: string | null;
      component?: string | null;
      new_value?: string | null;
      verified_at?: string | null;
    }>;
    tamper_history: {
      total: number;
      verified_change: number;
      verified_no_change: number;
      unverified: number;
    };
    plain_summary?: PlainSummary | null;
  };
  listing_description: string;
  disposition: 'repair' | 'reuse' | 'resell' | 'recycle' | string;
  source?: string;
}

export interface TrustScore {
  id: string;
  device_id: string;
  scan_id?: string | null;
  score: number;
  health_score?: number | null;
  breakdown: BreakdownItem[];
  rul_months: number | null;
  analysis: AnalysisResult;
  created_at: string;
}

export interface TamperEvent {
  id: string;
  device_id: string;
  scan_id?: string | null;
  event_type: string;
  detected_at: string;
  source: string;
  status: 'unverified' | 'verified_no_change' | 'verified_change' | string;
  sensor_id?: string | null;
  sensor_connection_status?: string | null;
  processing_status?: string | null;
  verification_outcome?: string | null;
  is_simulated?: boolean;
  metadata: {
    note?: string;
    simulated?: boolean;
    changed_components?: string[];
    flag_count?: number;
    evaluated_at?: string;
    sensor_id?: string;
    processing_status?: string;
    verification_outcome?: string;
  };
  created_at: string;
}

export type LifecycleEventType =
  | 'registration'
  | 'first_ownership_claim'
  | 'hardware_upgrade'
  | 'repair'
  | 'component_replacement'
  | 'ownership_transfer'
  | 'refurbishment'
  | 'recycling'
  | 'rebaseline';

export type VerificationStatus =
  | 'not_applicable'
  | 'verification_pending'
  | 'verified'
  | 'rejected';

export interface LifecycleEvent {
  id: string;
  device_id: string;
  event_type: LifecycleEventType;
  title: string;
  description: string;
  component?: string | null;
  previous_value?: string | null;
  new_value?: string | null;
  performed_by?: string | null;
  actor_email?: string | null;
  actor_name?: string | null;
  actor_role?: string | null;
  organization?: string | null;
  service_center_address?: string | null;
  part_changed?: boolean | null;
  verification_status: VerificationStatus;
  verification_notes?: string | null;
  verified_scan_id?: string | null;
  verified_at?: string | null;
  metadata?: Record<string, unknown>;
  created_at: string;
}

export interface OwnershipTransfer {
  id: string;
  device_id: string;
  from_owner_id: string;
  to_owner_email?: string | null;
  to_owner_id?: string | null;
  status: 'pending' | 'accepted' | 'cancelled' | string;
  notes?: string | null;
  created_at: string;
  completed_at?: string | null;
}

export interface RegistrationRequest {
  id: string;
  serial_number: string;
  brand?: string | null;
  model_name?: string | null;
  requester_email?: string | null;
  notes?: string | null;
  status: 'open' | 'reviewed' | 'registered' | 'rejected' | string;
  created_at: string;
}

export interface PublicPassport {
  device: {
    device_id: string;
    nickname: string;
    manufacturer_name?: string | null;
    brand?: string | null;
    model_name?: string | null;
    manufacturing_date?: string | null;
    manufacturing_location?: string | null;
    warranty_months?: number | null;
    warranty_expiry?: string | null;
    warranty_terms?: string | null;
    verification_status?: string;
    lifecycle_stage?: string;
    is_claimed?: boolean;
    has_pending_transfer?: boolean;
    created_at: string;
    last_scan_at?: string | null;
  };
  original_hardware?: HardwareSnapshot;
  hardware: HardwareSnapshot;
  latest_flags: Flag[];
  trust_score: {
    score: number;
    health_score?: number | null;
    breakdown: BreakdownItem[];
    rul_months: number | null;
    analysis: AnalysisResult;
    created_at: string;
  } | null;
  lifecycle_events: Array<Omit<LifecycleEvent, 'performed_by' | 'actor_email' | 'id' | 'device_id'>>;
  scan_history: Array<{
    scan_type?: string;
    flag_count: number;
    flags: Flag[];
    created_at: string;
  }>;
}

export type AgentLanguage = 'en' | 'hi' | 'mr';

export interface UserAgentPreferences {
  preferred_language: AgentLanguage;
  weekly_digest_enabled: boolean;
  digest_in_app_enabled: boolean;
  digest_email_enabled: boolean;
}

export interface NextBestActionResult {
  ok: boolean;
  device_id: string;
  action_key: string;
  priority: 'high' | 'medium' | 'low';
  language: AgentLanguage;
  recommended_action: string;
  reason: string;
  cta_label: string;
  cta_target: 'verify_hardware' | 'lifecycle' | 'scans' | 'hardware' | 'overview' | 'none' | string;
  source?: string;
}

export interface ReceiptExtractedData {
  receipt_type: 'purchase' | 'repair' | 'hardware_upgrade' | 'component_replacement' | 'warranty_service' | string;
  lifecycle_event_type: LifecycleEventType | string;
  store_or_service_center: string;
  service_center_address?: string;
  service_date: string;
  brand: string;
  model: string;
  serial_number: string;
  component: string | null;
  part_changed: boolean;
  replacement_or_upgrade_details: string;
  repair_description: string;
  amount_paid: string;
  warranty_info: string;
  confidence: number;
}

export interface ReceiptExtractionResponse {
  ok: boolean;
  receipt_id: string;
  file_type: 'pdf' | 'jpg' | 'png' | string;
  extraction_source?: string;
  extracted: ReceiptExtractedData;
  missing_fields: string[];
  device_match: {
    matched_device_id: string | null;
    match_confidence: 'high' | 'medium' | 'low' | 'none';
    reason: string;
  };
  candidate_devices: Array<{
    device_id: string;
    brand?: string | null;
    model_name?: string | null;
    nickname?: string | null;
    serial_number?: string | null;
  }>;
}

export interface WeeklyDigestRecord {
  id: string;
  user_id: string;
  device_id: string;
  period_key: string;
  language: AgentLanguage;
  title: string;
  bullets: string[];
  recommended_action: string;
  has_meaningful_changes: boolean;
  in_app_status: 'unread' | 'read' | 'skipped' | string;
  email_status: 'sent' | 'failed' | 'skipped' | 'not_configured' | string;
  created_at: string;
  read_at?: string | null;
}

export interface SerialPortInfo {
  port: string;
  description: string;
  hwid: string;
  likely_esp: boolean;
}

export interface TamperSensorAlert {
  event_id: string;
  device_id: string;
  sensor_id: string;
  event_type: string;
  detected_at: string;
  is_simulated: boolean;
  verification_outcome: string;
  processing_status: string;
  scan_id?: string | null;
  changed_components: string[];
}

export interface TamperSensorStatus {
  ok: boolean;
  pyserial_available?: boolean;
  configured: boolean;
  sensor_id?: string | null;
  device_id?: string | null;
  owner_id?: string | null;
  port_name?: string | null;
  active_port?: string | null;
  baud_rate?: number;
  polarity_verified?: boolean;
  inverted_polarity?: boolean;
  connection_status: 'connected' | 'disconnected' | 'reconnecting' | 'error' | 'not_configured' | string;
  enclosure_state: 'closed' | 'tampered' | 'unknown' | string;
  demo_active?: boolean;
  last_message?: string | null;
  last_seen_at?: string | null;
  last_event_at?: string | null;
  last_error?: string | null;
  verification_in_progress?: boolean;
  latest_alert?: TamperSensorAlert | null;
  retry_queue_count?: number;
  note?: string;
}

export interface DeviceHealthHistoryRow {
  id?: string;
  device_id: string;
  scan_id?: string | null;
  recorded_at: string;
  battery_health_pct: number | null;
  battery_cycle_count: number | null;
  battery_temperature: number | null;
  ssd_wear_pct: number | null;
  ssd_health_status: string | null;
  storage_usage_pct: number | null;
  cpu_temperature: number | null;
  gpu_temperature: number | null;
  cpu_utilization: number | null;
  memory_utilization: number | null;
  health_score: number | null;
  trust_score: number | null;
  device_age_months: number | null;
  additional_metrics: Record<string, unknown>;
}

export interface ComponentPrediction {
  component_type: 'battery' | 'ssd' | 'storage' | 'cpu' | 'gpu' | 'ram' | 'overall' | string;
  available: boolean;
  status: string;
  current_health: number | null;
  measurements: Record<string, unknown>;
  historical_degradation: string;
  degradation_rate: number | null;
  failure_probability: number | null;
  risk_level: 'low' | 'moderate' | 'high' | 'critical' | 'unavailable' | 'unknown' | string;
  confidence: number | null;
  predicted_future_condition: string;
  horizons: Array<{ horizon_days: number; predicted_health: number }>;
  recommended_monitoring_interval: string;
  recommended_action: string;
  unavailable_signals: string[];
  model_name: string;
  model_version: string;
  model_source: string;
}

export interface MaintenanceRecommendation {
  id?: string;
  device_id?: string;
  scan_id?: string | null;
  component_type: string;
  recommendation_type: string;
  priority: 'low' | 'medium' | 'high' | 'critical' | string;
  description: string;
  predicted_risk: number | null;
  recommended_action: string;
  timeframe?: string | null;
  status?: 'open' | 'acknowledged' | 'scheduled' | 'resolved' | 'dismissed' | string;
  created_at?: string;
  resolved_at?: string | null;
}

export interface JevDecisionResult {
  jev_available: boolean;
  engine: string;
  status_note: string;
  highest_priority: string | null;
  immediate_inspection_component: string | null;
  risk_level: string | null;
  risk_score: number | null;
  preventive_maintenance_30_days: boolean;
  suitable_for_continued_usage: boolean;
  replace_battery_soon: boolean;
  ssd_action: string | null;
  refurbish_vs_replace: string | null;
  decisions: Record<
    string,
    {
      type: string;
      choice?: string | null;
      score?: number | null;
      label?: string;
      noul?: number;
      decision?: boolean;
      confidence?: number | null;
      probabilities?: Record<string, number> | null;
      legend?: unknown;
    }
  >;
  recommendations: MaintenanceRecommendation[];
  state_summary: Record<string, unknown>;
}

export interface DiagnosticReportRecord {
  id?: string;
  device_id?: string;
  scan_id?: string | null;
  overall_rul_months: number | null;
  health_score: number | null;
  trust_score: number | null;
  degradation_status: string | null;
  prediction_mode: string;
  jev_available: boolean;
  llm_engine: string;
  report_text: string;
  report_sections: Record<string, unknown>;
  jev_decisions: JevDecisionResult | Record<string, unknown>;
  created_at?: string;
}

export interface PredictiveMaintenancePayload {
  device_id: string;
  recorded_snapshot?: DeviceHealthHistoryRow | null;
  history_count: number;
  history: DeviceHealthHistoryRow[];
  current_metrics: Record<string, unknown>;
  available_signals: Record<string, boolean>;
  anomaly_detection: {
    status: 'insufficient_data' | 'normal' | 'unusual_measurement' | string;
    is_anomalous: boolean;
    anomaly_score: number | null;
    method: 'none' | 'isolation_forest' | 'statistical_mad' | 'offline_cache' | string;
    anomalous_signals: Array<{
      signal: string;
      current: number;
      historical_median: number;
      deviation_sigma: number;
    }>;
    confirmed_failure: boolean;
    summary: string;
  };
  degradation_fingerprint: {
    device_id: string;
    classification: string;
    history_count: number;
    observation_span_months: number;
    rates: {
      battery_degradation_rate_per_month: number | null;
      battery_cycle_rate_per_month: number | null;
      ssd_wear_rate_per_month: number | null;
      health_score_slope_per_month: number | null;
    };
    step_anomalies?: {
      battery: { latest_delta: number; historical_median_delta: number | null; severity: string } | null;
      ssd: { latest_delta: number; historical_median_delta: number | null; severity: string } | null;
    };
    thermal_patterns?: {
      cpu: { available: boolean; current_c: number | null; baseline_mean_c: number | null; delta_c: number | null; anomaly: boolean };
      gpu: { available: boolean; current_c: number | null; baseline_mean_c: number | null; delta_c: number | null; anomaly: boolean };
    };
    replacement_events_count: number;
    reasons: string[];
  };
  rul_prediction: {
    overall_device_health: number;
    estimated_rul_months: number | null;
    legacy_rul_months?: number | null;
    expected_health_3m: number | null;
    expected_health_6m: number | null;
    expected_health_12m: number | null;
    future_health_projections?: Record<
      string,
      {
        months: number;
        predicted_health: number;
        lower_bound: number;
        upper_bound: number;
        basis: string;
      }
    >;
    overall_failure_risk: number | null;
    risk_category: 'low' | 'moderate' | 'high' | 'critical' | 'unknown' | string;
    uncertainty?: {
      radius_months: number | null;
      lower_months: number | null;
      upper_months: number | null;
      confidence_label: string;
    };
    repairability_adjusted?: boolean;
    repairability_note?: string;
    model_source: string;
    model_name: string;
    model_version: string;
    factors?: Array<{
      name: string;
      multiplier: number;
      note: string;
      basis: string;
    }>;
    limitations?: string[];
  };
  component_predictions: ComponentPrediction[];
  model_status: {
    ml_ready: boolean;
    active_mode: string;
    mode_label: string;
    model_name: string;
    model_version: string;
    last_trained_at: string | null;
    training_samples: number;
    labelled_failures: number;
    min_required_samples: number;
    min_required_failures: number;
    validation_metrics: Record<string, unknown> | null;
    is_synthetic_model: boolean;
    reasons: string[];
  };
}
