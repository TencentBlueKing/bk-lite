'use client';

import React from 'react';
import { Checkbox, Empty, Spin } from 'antd';
import { useTranslation } from '@/utils/i18n';
import { permissionOperationLabel } from '@/app/system-manager/utils/permissionMenuTitles';
import type { FlatMenuRow } from '@/app/system-manager/utils/roleMenuCheckedKeys';

interface UserRoleMenuGridProps {
  rows: FlatMenuRow[];
  checkedKeys: Record<string, string[]>;
  onChange: React.Dispatch<React.SetStateAction<Record<string, string[]>>>;
  readOnly?: boolean;
  loading?: boolean;
  maxHeight?: number;
}

const UserRoleMenuGrid: React.FC<UserRoleMenuGridProps> = ({
  rows,
  checkedKeys,
  onChange,
  readOnly = false,
  loading = false,
  maxHeight,
}) => {
  const { t } = useTranslation();

  return (
    <Spin spinning={loading}>
      {rows.length === 0 ? (
        <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} />
      ) : (
        <div
          className="overflow-hidden rounded border border-[var(--color-border-2)]"
          style={maxHeight ? { maxHeight } : undefined}
        >
          <div className="grid grid-cols-[12rem_minmax(0,1fr)] border-b border-[var(--color-border-2)] bg-[var(--color-fill-1)] px-2.5 py-1.5 text-xs font-medium text-[var(--color-text-2)]">
            <span className="pr-3">{t('system.role.permission.menu')}</span>
            <span>{t('system.role.permission.operation')}</span>
          </div>
          <div
            className="overflow-y-auto"
            style={maxHeight ? { maxHeight: maxHeight - 36 } : undefined}
          >
            {rows.map((row, index) => {
              const isLast = index === rows.length - 1;
              return (
                <div
                  key={row.name}
                  className={`grid grid-cols-[12rem_minmax(0,1fr)] bg-[var(--color-bg)] px-2.5 text-[13px] text-[var(--color-text-1)] ${
                    isLast ? '' : 'border-b border-[var(--color-border-2)]'
                  }`}
                >
                  <div className="flex min-w-0 items-center py-1.5 pr-3">
                    <span className="truncate">{row.title}</span>
                  </div>
                  <div className="flex min-w-0 flex-wrap items-center gap-x-3 gap-y-1 py-1.5">
                    {row.operations.map((operation) => (
                      <Checkbox
                        key={operation}
                        disabled={readOnly}
                        checked={(checkedKeys[row.name] || []).includes(operation)}
                        onChange={(event) => {
                          const checked = event.target.checked;
                          onChange((prev) => {
                            const current = prev[row.name] || [];
                            return {
                              ...prev,
                              [row.name]: checked
                                ? [...current, operation]
                                : current.filter((item) => item !== operation),
                            };
                          });
                        }}
                      >
                        {permissionOperationLabel(operation, t)}
                      </Checkbox>
                    ))}
                  </div>
                </div>
              );
            })}
          </div>
        </div>
      )}
    </Spin>
  );
};

export default UserRoleMenuGrid;
