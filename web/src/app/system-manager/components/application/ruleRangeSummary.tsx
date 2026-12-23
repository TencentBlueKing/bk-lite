'use client';

import React, { useEffect, useRef, useState } from 'react';
import { Popover, Table } from 'antd';
import { CaretDownOutlined } from '@ant-design/icons';
import EllipsisWithTooltip from '@/components/ellipsis-with-tooltip';
import { useTranslation } from '@/utils/i18n';
import {
  summarizeRuleRange,
  type RuleRangeEntry,
} from '@/app/system-manager/utils/ruleRange';
import type { DataItem } from '@/app/system-manager/types/permission';

interface RuleRangeSummaryProps {
  parts: Array<string | RuleRangeEntry>;
  rules?: DataItem['rules'];
  emptyText?: string;
}

function asEntry(part: string | RuleRangeEntry): RuleRangeEntry {
  if (typeof part !== 'string') {
    return part;
  }
  return { objectType: '', resourceName: part, scope: '', text: part };
}

const RuleRangeSummary: React.FC<RuleRangeSummaryProps> = ({
  parts,
  rules,
  emptyText,
}) => {
  const { t } = useTranslation();
  const [open, setOpen] = useState(false);
  const [pinned, setPinned] = useState(false);
  const closeTimer = useRef<number | null>(null);
  const triggerRef = useRef<HTMLButtonElement>(null);
  const panelRef = useRef<HTMLDivElement>(null);
  const entries = parts.map(asEntry);
  const summary = rules
    ? summarizeRuleRange(rules, t)
    : entries.length === 0
      ? { kind: 'unconfigured' as const, text: emptyText || t('system.permission.noGrantScope', '未配置授权范围') }
      : {
        kind: 'granted' as const,
        text: t('system.user.form.ruleRangeSummary', '{typeCount} 个类型，{scope}', {
          typeCount: String(entries.length),
          scope: t('system.user.form.ruleRangeSpecificCount', '{count} 个{unit}', {
            count: String(entries.length),
            unit: t('system.user.form.ruleRangeUnitResource', '资源'),
          }),
        }),
      };

  const clearCloseTimer = () => {
    if (closeTimer.current != null) {
      window.clearTimeout(closeTimer.current);
      closeTimer.current = null;
    }
  };

  const keepOpen = () => {
    clearCloseTimer();
    setOpen(true);
  };

  const scheduleClose = () => {
    if (pinned) {
      return;
    }
    clearCloseTimer();
    closeTimer.current = window.setTimeout(() => setOpen(false), 160);
  };

  useEffect(() => () => clearCloseTimer(), []);

  useEffect(() => {
    if (!pinned) {
      return;
    }
    const onPointerDown = (event: MouseEvent) => {
      const target = event.target as Node;
      if (triggerRef.current?.contains(target) || panelRef.current?.contains(target)) {
        return;
      }
      setPinned(false);
      setOpen(false);
    };
    document.addEventListener('mousedown', onPointerDown);
    return () => document.removeEventListener('mousedown', onPointerDown);
  }, [pinned]);

  if (summary.kind !== 'granted') {
    return <span className="text-[var(--color-text-3)]">{emptyText && summary.kind === 'unconfigured' ? emptyText : summary.text}</span>;
  }

  const detailTable = (
    <div
      ref={panelRef}
      className="max-h-72 w-[420px] max-w-[calc(100vw-48px)] overflow-auto"
      onMouseEnter={keepOpen}
      onMouseLeave={scheduleClose}
    >
      <Table
        size="small"
        pagination={false}
        rowKey={(row) => row.text}
        dataSource={entries}
        columns={[
          {
            title: t('system.permission.grantObject', '授权对象'),
            dataIndex: 'objectType',
            width: 96,
            render: (value: string) => value || t('system.permission.resourceTypeField', '资源类型'),
          },
          {
            title: t('system.permission.resourceTypeField', '资源类型'),
            dataIndex: 'resourceName',
            ellipsis: true,
            render: (value: string) => (
              <EllipsisWithTooltip text={value} className="block max-w-[140px] truncate" getPopupContainer={() => document.body} />
            ),
          },
          {
            title: t('system.permission.grantScope', '授权范围'),
            dataIndex: 'scope',
            ellipsis: true,
          },
        ]}
      />
    </div>
  );

  const active = open || pinned;

  return (
    <div className="flex min-w-0 items-center gap-1">
      <EllipsisWithTooltip
        text={summary.text}
        className="min-w-0 truncate text-[13px] text-[var(--color-text-1)]"
        getPopupContainer={() => document.body}
      />
      <Popover
        open={open}
        trigger={[]}
        placement="bottomLeft"
        arrow={false}
        destroyOnHidden
        getPopupContainer={() => document.body}
        content={detailTable}
      >
        <button
          ref={triggerRef}
          type="button"
          aria-expanded={open}
          aria-label={t('system.user.form.ruleRangeViewDetail', '详情')}
          className={`inline-flex shrink-0 cursor-pointer items-center border-0 bg-transparent p-0 ${
            active ? 'text-[var(--color-primary)]' : 'text-[var(--color-text-3)]'
          } hover:text-[var(--color-primary)]`}
          onMouseEnter={keepOpen}
          onMouseLeave={scheduleClose}
          onFocus={keepOpen}
          onBlur={scheduleClose}
          onClick={(event) => {
            event.stopPropagation();
            clearCloseTimer();
            if (pinned) {
              setPinned(false);
              setOpen(false);
              return;
            }
            setPinned(true);
            setOpen(true);
          }}
        >
          <CaretDownOutlined
            aria-hidden
            className={`text-[12px] transition-transform ${open ? 'rotate-180' : ''}`}
          />
        </button>
      </Popover>
    </div>
  );
};

export default RuleRangeSummary;
