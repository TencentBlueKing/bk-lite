'use client';

import React, { useState } from 'react';
import { FilterOutlined } from '@ant-design/icons';
import { isAuditLogFilterableValue } from '@/app/system-manager/utils/auditLogQuery';

interface AuditLogQuickFilterCellProps {
  display: React.ReactNode;
  filterValue: unknown;
  label: string;
  onFilter: (value: string) => void;
}

const AuditLogQuickFilterCell: React.FC<AuditLogQuickFilterCellProps> = ({
  display,
  filterValue,
  label,
  onFilter,
}) => {
  const [hovered, setHovered] = useState(false);
  const canFilter = isAuditLogFilterableValue(filterValue);

  return (
    <span
      className="inline-flex max-w-full items-center gap-1"
      onMouseEnter={() => setHovered(true)}
      onMouseLeave={() => setHovered(false)}
    >
      <span className="min-w-0 truncate">{display}</span>
      {canFilter && hovered ? (
        <button
          type="button"
          className="inline-flex shrink-0 text-[var(--color-text-3)] hover:text-[var(--color-primary)]"
          aria-label={label}
          onClick={(event) => {
            event.stopPropagation();
            onFilter(String(filterValue).trim());
          }}
        >
          <FilterOutlined />
        </button>
      ) : null}
    </span>
  );
};

export default AuditLogQuickFilterCell;
