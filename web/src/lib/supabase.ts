// src/lib/supabase.ts
import { createClient } from '@supabase/supabase-js';
import type { UserRole } from '../types';

const supabaseUrl = (import.meta.env.VITE_SUPABASE_URL as string | undefined) || '';
const supabaseAnonKey = (import.meta.env.VITE_SUPABASE_ANON_KEY as string | undefined) || '';

export const AGENT_API_URL =
  ((import.meta.env.VITE_AGENT_API_URL as string | undefined) || 'http://127.0.0.1:8787').replace(/\/$/, '');

export const isSupabaseConfigured = Boolean(
  supabaseUrl &&
    supabaseAnonKey &&
    !supabaseUrl.includes('placeholder') &&
    !supabaseAnonKey.includes('placeholder')
);

if (!isSupabaseConfigured) {
  console.error(
    '[ProductDNA] Missing Supabase environment variables. ' +
      'Copy web/.env.example to web/.env and fill in VITE_SUPABASE_URL and VITE_SUPABASE_ANON_KEY.'
  );
}

export const supabase = createClient(
  supabaseUrl || 'https://placeholder.supabase.co',
  supabaseAnonKey || 'placeholder-key'
);

export function getErrorMessage(err: unknown, fallback = 'Operation failed.'): string {
  if (err instanceof Error && err.message) return err.message;
  if (err && typeof err === 'object' && 'message' in err) {
    const msg = (err as { message?: unknown }).message;
    if (typeof msg === 'string' && msg.trim()) return msg;
  }
  return fallback;
}

// ── Verification Labels ────────────────────────────────────────────────────

export function verificationStatusMeta(status?: string): {
  label: string;
  badgeType: 'success' | 'danger' | 'warning' | 'muted';
} {
  switch (status) {
    case 'verified':
      return { label: 'Original Hardware Verified', badgeType: 'success' };
    case 'hardware_modified':
    case 'tamper_alert':
    case 'unverified_changes':
      return { label: 'Hardware Modified', badgeType: 'danger' };
    case 'verification_pending':
      return { label: 'Verification Pending', badgeType: 'warning' };
    case 'not_registered':
      return { label: 'Not Registered', badgeType: 'muted' };
    default:
      return { label: status || 'Verification Pending', badgeType: 'warning' };
  }
}

// ── Role & Permission Helpers ──────────────────────────────────────────────

export const ROLE_LABELS: Record<UserRole, string> = {
  manufacturer: 'Manufacturer',
  owner: 'Device Owner',
  service_center: 'Authorized Service Center',
  refurbisher: 'Refurbisher / Reseller',
  buyer: 'Buyer',
  recycler: 'Recycler',
};

export const ROLE_PERMISSIONS: Record<UserRole, string[]> = {
  manufacturer: ['Register factory devices & original hardware', 'Generate QR codes', 'View registered products'],
  owner: ['Claim purchased device', 'Run hardware verification scans', 'Log service/repair center visits', 'Initiate ownership transfer'],
  service_center: ['Submit repair & upgrade records with location', 'Verify updates against scans', 'Record refurbishment', 'Authorize re-baseline'],
  refurbisher: ['Record refurbishment', 'Submit upgrades/repairs', 'Verify updates', 'Transfer ownership'],
  buyer: ['Scan QR or search serial number', 'Inspect full device passport', 'Claim purchased device or accept transfer'],
  recycler: ['Record recycling & end-of-life status', 'Inspect hardware inventory'],
};

export const SCAN_VERIFIABLE_COMPONENTS = new Set([
  'ram',
  'storage',
  'battery',
  'gpu',
  'cpu',
  'motherboard',
  'bios',
]);

export function isScanVerifiableComponent(component?: string | null): boolean {
  if (!component) return false;
  return SCAN_VERIFIABLE_COMPONENTS.has(component.trim().toLowerCase());
}

export function repairVerificationBadge(status?: string | null): {
  label: string;
  badgeClass: string;
} {
  switch (status) {
    case 'verified':
      return { label: 'Validated by Scan', badgeClass: 'badge-success' };
    case 'rejected':
      return { label: 'Scan Mismatch', badgeClass: 'badge-danger' };
    case 'verification_pending':
      return { label: 'Verification Pending', badgeClass: 'badge-warning' };
    default:
      return { label: 'Not Scan-Verifiable', badgeClass: 'badge-muted' };
  }
}

export function canRegisterDevice(role?: UserRole | null): boolean {
  return role === 'manufacturer';
}

export function canRunScan(role?: UserRole | null): boolean {
  return Boolean(role && ['manufacturer', 'owner', 'service_center', 'refurbisher'].includes(role));
}

export function canSubmitServiceUpdate(role?: UserRole | null, isDeviceOwner = true): boolean {
  if (!role) return false;
  if (role === 'owner') return isDeviceOwner;
  return ['service_center', 'refurbisher', 'manufacturer'].includes(role);
}

export function canVerifyServiceUpdate(role?: UserRole | null, isDeviceOwner = true): boolean {
  if (!role) return false;
  if (role === 'owner') return isDeviceOwner;
  return ['service_center', 'manufacturer', 'refurbisher'].includes(role);
}

export function canTransferOwnership(role?: UserRole | null, isDeviceOwner = false): boolean {
  if (role === 'refurbisher') return true;
  return role === 'owner' && isDeviceOwner;
}

export function canRecordRefurbishment(role?: UserRole | null): boolean {
  return Boolean(role && ['refurbisher', 'service_center'].includes(role));
}

export function canRecordRecycling(role?: UserRole | null): boolean {
  return role === 'recycler';
}

export function canAuthorizeRebaseline(role?: UserRole | null): boolean {
  return Boolean(role && ['manufacturer', 'service_center'].includes(role));
}
