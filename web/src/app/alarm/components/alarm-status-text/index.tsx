import React from 'react';

const STATUS_DOT: Record<string, string> = {
  pending: 'var(--color-warning)',
  processing: 'var(--color-primary)',
  firing: 'var(--color-primary)',
  new: 'var(--color-primary)',
  received: 'var(--color-success)',
  resolved: 'var(--color-success)',
  auto_recovery: 'var(--color-success)',
  unassigned: 'var(--color-text-4)',
  closed: 'var(--color-text-4)',
  auto_close: 'var(--color-text-4)',
  shield: 'var(--color-text-4)',
};

const QUIET_STATUS_DOT: Record<string, string> = {
  pending: '#98A2B3',
  processing: '#3975D6',
  unassigned: '#98A2B3',
};

interface AlarmStatusTextProps {
  status?: string;
  label: React.ReactNode;
  quiet?: boolean;
}

const AlarmStatusText: React.FC<AlarmStatusTextProps> = ({ status, label, quiet = false }) => {
  if (label === '--' || label === '' || label == null) {
    return <span>--</span>;
  }

  const quietDot = quiet ? QUIET_STATUS_DOT[status || ''] : undefined;

  return (
    <span
      className="inline-flex max-w-full items-center gap-1.5 font-normal"
      style={{ color: quietDot ? '#475569' : 'var(--table-text)' }}
    >
      <span
        className="inline-block h-1.5 w-1.5 shrink-0 rounded-full"
        style={{ backgroundColor: quietDot || STATUS_DOT[status || ''] || 'var(--color-text-4)' }}
      />
      <span className="min-w-0 truncate">{label}</span>
    </span>
  );
};

export default AlarmStatusText;
