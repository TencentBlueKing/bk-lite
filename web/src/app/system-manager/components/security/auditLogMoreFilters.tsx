'use client';

import React, { useState } from 'react';
import { Button, Popover, Tooltip } from 'antd';
import { FilterOutlined } from '@ant-design/icons';
import { useTranslation } from '@/utils/i18n';

export interface AuditLogMoreFilterSummary {
  label: string;
  value: string;
}

interface AuditLogMoreFiltersProps {
  count: number;
  summaries: AuditLogMoreFilterSummary[];
  children: React.ReactNode;
  onConfirm: () => void;
  onReset: () => void;
}

const AuditLogMoreFilters: React.FC<AuditLogMoreFiltersProps> = ({
  count,
  summaries,
  children,
  onConfirm,
  onReset,
}) => {
  const { t } = useTranslation();
  const [open, setOpen] = useState(false);
  const active = count > 0;
  const summaryText = summaries.map((item) => `${item.label}: ${item.value}`).join('\n');

  const button = (
    <Button
      icon={<FilterOutlined />}
      type={active ? 'primary' : 'default'}
      ghost={active}
    >
      {active
        ? `${t('system.security.moreFilters')} (${count})`
        : t('system.security.moreFilters')}
    </Button>
  );

  return (
    <Popover
      trigger="click"
      open={open}
      onOpenChange={setOpen}
      placement="bottomLeft"
      content={(
        <div className="flex w-[420px] flex-col gap-3">
          <div className="text-sm font-medium text-[var(--color-text-1)]">
            {t('system.security.moreFilters')}
          </div>
          <div className="grid grid-cols-2 gap-3">
            {children}
          </div>
          <div className="flex justify-end gap-2">
            <Button
              onClick={() => {
                onReset();
                setOpen(false);
              }}
            >
              {t('common.reset')}
            </Button>
            <Button
              type="primary"
              onClick={() => {
                onConfirm();
                setOpen(false);
              }}
            >
              {t('system.security.moreFiltersConfirm')}
            </Button>
          </div>
        </div>
      )}
    >
      {active ? <Tooltip title={<span className="whitespace-pre-line">{summaryText}</span>}>{button}</Tooltip> : button}
    </Popover>
  );
};

export default AuditLogMoreFilters;
