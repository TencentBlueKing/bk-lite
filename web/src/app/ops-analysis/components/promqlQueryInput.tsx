'use client';

import React from 'react';
import { Button, Input } from 'antd';
import {
  ArrowDownOutlined,
  ArrowUpOutlined,
  DeleteOutlined,
} from '@ant-design/icons';

import { FilterTokenInput } from '@/app/ops-analysis/components/filterTokenInput';
import { editorPromqlRows, type PromqlRow } from '@/app/ops-analysis/utils/promqlRows';

type PromqlTranslate = (
  key: string,
  defaultValue?: string,
  values?: Record<string, string | number>,
) => string;

interface PromqlQueryInputProps {
  t: PromqlTranslate;
  value?: string | PromqlRow[];
  onChange?: (value: string | PromqlRow[]) => void;
  id?: string;
  disabled?: boolean;
}

export const PromqlQueryInput: React.FC<PromqlQueryInputProps> = ({
  t,
  value,
  onChange,
  id,
  disabled = false,
}) => {
  const rows = editorPromqlRows(value);
  const multiple = rows.length >= 2;
  const queryPlaceholder = t('dashboard.filterTokenHint', '输入 $ 引用全局筛选变量');
  const legendLabel = t('dashboard.promqlLegend', '图例');

  const writeRows = (next: PromqlRow[]) => {
    const kept = next.length ? next : [{ legend: '', query: '' }];
    if (kept.length === 1 && !kept[0].legend.trim()) {
      onChange?.(kept[0].query);
      return;
    }
    onChange?.(kept);
  };

  const updateRow = (index: number, patch: Partial<PromqlRow>) => {
    writeRows(rows.map((row, rowIndex) => (
      rowIndex === index ? { ...row, ...patch } : row
    )));
  };

  const moveRow = (index: number, offset: number) => {
    const target = index + offset;
    if (target < 0 || target >= rows.length) {
      return;
    }
    const next = [...rows];
    const [row] = next.splice(index, 1);
    next.splice(target, 0, row);
    writeRows(next);
  };

  return (
    <div className="flex flex-col gap-2">
      {rows.map((row, index) => (
        <div key={index} className="flex items-center gap-2">
          <Input
            value={row.legend ?? ''}
            disabled={disabled}
            placeholder={legendLabel}
            aria-label={legendLabel}
            className="!w-32 shrink-0"
            onChange={(event) => updateRow(index, { legend: event.target.value })}
          />
          <div className="min-w-0 flex-1">
            <FilterTokenInput
              t={t}
              id={index === 0 ? id : undefined}
              multiline
              rows={2}
              value={row.query ?? ''}
              onChange={(next) => updateRow(index, { query: next })}
              placeholder={queryPlaceholder}
              hint=""
              className="w-full resize-y"
              disabled={disabled}
            />
          </div>
          {multiple ? (
            <div className="flex shrink-0 items-center">
              <Button
                type="text"
                htmlType="button"
                size="small"
                className="!h-8 !w-7 !px-0 text-(--color-text-3)"
                icon={<ArrowUpOutlined />}
                aria-label={t('dashboard.promqlMoveUp', '上移')}
                disabled={disabled || index === 0}
                onClick={() => moveRow(index, -1)}
              />
              <Button
                type="text"
                htmlType="button"
                size="small"
                className="!h-8 !w-7 !px-0 text-(--color-text-3)"
                icon={<ArrowDownOutlined />}
                aria-label={t('dashboard.promqlMoveDown', '下移')}
                disabled={disabled || index === rows.length - 1}
                onClick={() => moveRow(index, 1)}
              />
              <Button
                type="text"
                htmlType="button"
                size="small"
                className="!h-8 !w-7 !px-0 text-(--color-text-3)"
                icon={<DeleteOutlined />}
                aria-label={t('common.delete', '删除')}
                disabled={disabled}
                onClick={() => writeRows(rows.filter((_, rowIndex) => rowIndex !== index))}
              />
            </div>
          ) : null}
        </div>
      ))}
    </div>
  );
};
