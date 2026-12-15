'use client';

import React from 'react';
import { Checkbox, Empty, Spin } from 'antd';
import { CheckOutlined } from '@ant-design/icons';
import { useTranslation } from '@/utils/i18n';
import { permissionOperationLabel } from '@/app/system-manager/utils/permissionMenuTitles';
import { applyMenuOperationToggle, descendantOperationRefs, menuNodeCheckState } from '@/app/system-manager/utils/roleMenuCheckedKeys';
import type { Menu } from '@/app/system-manager/types/application';

interface UserRoleMenuGridProps {
  menus: Menu[];
  checkedKeys: Record<string, string[]>;
  onChange: React.Dispatch<React.SetStateAction<Record<string, string[]>>>;
  readOnly?: boolean;
  loading?: boolean;
  maxHeight?: number;
  fill?: boolean;
}

function MenuTree({
  nodes,
  depth,
  checkedKeys,
  onChange,
  readOnly,
}: {
  nodes: Menu[];
  depth: number;
  checkedKeys: Record<string, string[]>;
  onChange: UserRoleMenuGridProps['onChange'];
  readOnly: boolean;
}) {
  const { t } = useTranslation();

  const toggleNode = (node: Menu, checked: boolean) => {
    const targets = descendantOperationRefs(node);
    onChange((prev) => {
      const next = { ...prev };
      targets.forEach(({ name, operation }) => {
        const current = new Set(next[name] || []);
        if (checked) {
          current.add(operation);
        } else {
          current.delete(operation);
        }
        next[name] = [...current];
      });
      return next;
    });
  };

  return (
    <>
      {nodes.map((node) => {
        const operations = descendantOperationRefs(node);
        const selection = menuNodeCheckState(node, checkedKeys);
        const checked = selection.checked;
        const indeterminate = selection.indeterminate;
        return (
          <React.Fragment key={node.name}>
            <div className="grid grid-cols-[10rem_minmax(0,1fr)] border-b border-[var(--color-border-2)] bg-[var(--color-bg)] px-2.5 text-[13px] text-[var(--color-text-1)] last:border-b-0">
              <div className="flex min-w-0 items-center gap-1.5 py-1.5 pr-2" style={{ paddingLeft: depth * 16 }}>
                {readOnly ? (
                  <>
                    {checked || indeterminate ? (
                      <CheckOutlined className="shrink-0 text-[10px] text-[var(--color-text-1)]" />
                    ) : (
                      <span className="inline-block w-2.5 shrink-0" />
                    )}
                    <span className="truncate">{node.display_name || node.name}</span>
                  </>
                ) : (
                  <Checkbox
                    disabled={operations.length === 0}
                    checked={checked}
                    indeterminate={indeterminate}
                    onChange={(event) => toggleNode(node, event.target.checked)}
                  >
                    <span className="truncate">{node.display_name || node.name}</span>
                  </Checkbox>
                )}
              </div>
              <div className="flex min-w-0 flex-wrap items-center gap-x-3 gap-y-1 py-1.5">
                {(node.operation || []).map((operation) => {
                  const granted = (checkedKeys[node.name] || []).includes(operation);
                  if (readOnly) {
                    return (
                      <span key={operation} className="inline-flex items-center gap-1">
                        {granted ? (
                          <CheckOutlined className="text-[10px] text-[var(--color-text-1)]" />
                        ) : null}
                        <span className={granted ? 'text-[var(--color-text-1)]' : 'text-[var(--color-text-3)]'}>
                          {permissionOperationLabel(operation, t)}
                        </span>
                      </span>
                    );
                  }
                  return (
                    <Checkbox
                      key={operation}
                      checked={granted}
                      onChange={(event) => {
                        const nextChecked = event.target.checked;
                        onChange((prev) => applyMenuOperationToggle(
                          prev,
                          node.name,
                          operation,
                          nextChecked,
                          node.operation || [],
                        ));
                      }}
                    >
                      {permissionOperationLabel(operation, t)}
                    </Checkbox>
                  );
                })}
              </div>
            </div>
            {node.children?.length ? (
              <MenuTree
                nodes={node.children}
                depth={depth + 1}
                checkedKeys={checkedKeys}
                onChange={onChange}
                readOnly={readOnly}
              />
            ) : null}
          </React.Fragment>
        );
      })}
    </>
  );
}

const UserRoleMenuGrid: React.FC<UserRoleMenuGridProps> = ({
  menus,
  checkedKeys,
  onChange,
  readOnly = false,
  loading = false,
  maxHeight,
  fill = false,
}) => {
  const { t } = useTranslation();

  return (
    <Spin
      spinning={loading}
      wrapperClassName={fill ? 'flex h-full min-h-0 flex-col [&_.ant-spin-container]:flex [&_.ant-spin-container]:h-full [&_.ant-spin-container]:min-h-0 [&_.ant-spin-container]:flex-col' : undefined}
    >
      {menus.length === 0 ? (
        <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} />
      ) : (
        <div
          className={`overflow-hidden ${readOnly ? '' : 'rounded border border-[var(--color-border-2)]'} ${fill ? 'flex h-full min-h-0 flex-col' : ''}`}
          style={maxHeight ? { maxHeight } : undefined}
        >
          <div className="grid shrink-0 grid-cols-[10rem_minmax(0,1fr)] border-b border-[var(--ant-table-border-color,var(--color-border))] bg-[var(--ant-table-header-bg,#fafafa)] px-3 py-1.5 text-sm font-semibold text-[var(--ant-table-header-color,var(--color-text-1))]">
            <span className="pr-3">{t('system.role.permission.menu')}</span>
            <span>{t('system.role.permission.operation')}</span>
          </div>
          <div
            className={fill ? 'min-h-0 flex-1 overflow-y-auto' : 'overflow-y-auto'}
            style={maxHeight ? { maxHeight: maxHeight - 36 } : undefined}
          >
            <MenuTree
              nodes={menus}
              depth={0}
              checkedKeys={checkedKeys}
              onChange={onChange}
              readOnly={readOnly}
            />
          </div>
        </div>
      )}
    </Spin>
  );
};

export default UserRoleMenuGrid;
