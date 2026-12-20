import { AlertTriangle, CheckCircle2, Info, ShieldAlert } from 'lucide-react';
import type { DiscoveryStatus } from '../../api/dhruvaClient';

interface AssistantStatusProps {
  status: DiscoveryStatus;
}

const STATUS_META: Record<
  DiscoveryStatus,
  { label: string; cls: string; icon: typeof CheckCircle2 }
> = {
  verified: {
    label: 'Verified from official sources',
    cls: 'bg-[#dcfce7] text-[#166534] border-[#166534]/30',
    icon: CheckCircle2,
  },
  partial: {
    label: 'Partial official match',
    cls: 'bg-[#fff7e6] text-[#6b4b00] border-[#f0d9a8]',
    icon: Info,
  },
  clarify: {
    label: 'Clarification needed',
    cls: 'bg-[#EBE2F3] text-[#42265E] border-[#42265E]/30',
    icon: Info,
  },
  unable_to_verify: {
    label: 'Unable to verify from official sources',
    cls: 'bg-[#fff7e6] text-[#6b4b00] border-[#f0d9a8]',
    icon: AlertTriangle,
  },
  official_route: {
    label: 'Official AU Bank channel',
    cls: 'bg-[#EBE2F3] text-[#42265E] border-[#42265E]/30',
    icon: Info,
  },
  blocked: {
    label: 'Protected by privacy policy',
    cls: 'bg-[#fef2f2] text-[#991b1b] border-[#fecaca]',
    icon: ShieldAlert,
  },
  unavailable: {
    label: 'Assistant temporarily unavailable',
    cls: 'bg-[#fff7e6] text-[#6b4b00] border-[#f0d9a8]',
    icon: AlertTriangle,
  },
};

export default function AssistantStatus({ status }: AssistantStatusProps) {
  const meta = STATUS_META[status] ?? STATUS_META.unable_to_verify;
  const Icon = meta.icon;

  return (
    <span
      className={`inline-flex items-center gap-1.5 text-[11px] font-medium px-2.5 py-0.5 rounded-full border ${meta.cls}`}
    >
      <Icon className="w-3.5 h-3.5 shrink-0" aria-hidden="true" />
      <span>{meta.label}</span>
    </span>
  );
}
