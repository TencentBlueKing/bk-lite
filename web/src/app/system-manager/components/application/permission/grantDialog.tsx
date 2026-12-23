'use client';

import { tableColumn } from '@/components/custom-table/tableColumn';
import React, { useState } from 'react';
import { Button, Checkbox, Input, Modal, Radio, Select, Spin, Tabs } from 'antd';
import { ExclamationCircleOutlined } from '@ant-design/icons';
import CustomTable from '@/components/custom-table';
import { useTranslation } from '@/utils/i18n';
import { USER_FORM_NOTICE, USER_FORM_NOTICE_ICON } from '@/app/system-manager/components/user/userDrawerVisual';
import { pageSelection, rowMatches, type ResourceGrant } from '@/app/system-manager/utils/grantEditor';
import type { DataPermission, PaginationInfo } from '@/app/system-manager/types/permission';

interface GrantDialogProps {
  open: boolean;
  title: string;
  grant: ResourceGrant;
  loading: boolean;
  rows: DataPermission[];
  pagination: PaginationInfo;
  onTableChange: (pagination: PaginationInfo) => void;
  onCancel: () => void;
  onConfirm: (grant: ResourceGrant) => void;
}

const GrantDialog: React.FC<GrantDialogProps> = ({
  open,
  title,
  grant,
  loading,
  rows,
  pagination,
  onTableChange,
  onCancel,
  onConfirm,
}) => {
  const { t } = useTranslation();
  const [draft, setDraft] = useState(grant);
  const [query, setQuery] = useState(pagination.query || '');
  const [batchKey, setBatchKey] = useState(0);
  const [selectedOnly, setSelectedOnly] = useState(false);
  const [selectedPage, setSelectedPage] = useState(1);
  const [missingInstances, setMissingInstances] = useState(false);

  const showIp = rows.some((row) => row.ip) || draft.instances.some((row) => row.ip);
  const visibleRows = rows.filter((row) => rowMatches(row, query));
  const selectedVisible = draft.instances.filter((row) => rowMatches(row, query));
  const selectedPageSize = pagination.pageSize || 10;
  const selectedPageCount = Math.max(1, Math.ceil(selectedVisible.length / selectedPageSize));
  const currentSelectedPage = Math.min(selectedPage, selectedPageCount);
  const selectedPageRows = selectedVisible.slice(
    (currentSelectedPage - 1) * selectedPageSize,
    currentSelectedPage * selectedPageSize,
  );
  const tableRows = selectedOnly ? selectedPageRows : visibleRows;
  const selectedIds = draft.instances.map((row) => String(row.id));

  const runSearch = (value: string) => {
    setQuery(value);
    onTableChange({
      current: 1,
      pageSize: pagination.pageSize || 10,
      total: pagination.total,
      query: value,
    });
  };

  const toggle = (row: DataPermission, checked: boolean) => {
    setMissingInstances(false);
    setDraft((current) => {
      const id = String(row.id);
      const instances = checked
        ? (current.instances.some((item) => String(item.id) === id)
          ? current.instances
          : [...current.instances, { id, name: row.name, ip: row.ip }])
        : current.instances.filter((item) => String(item.id) !== id);
      return { ...current, instances };
    });
  };

  const confirm = () => {
    if (draft.scope === 'specific' && draft.instances.length === 0) {
      setMissingInstances(true);
      return;
    }
    onConfirm(draft.scope === 'all' ? { ...draft, instances: [] } : draft);
  };

  const columns = [
    { title: t('common.name'), dataIndex: 'name', key: 'name' },
    ...(showIp ? [tableColumn('ip', t('system.permission.ip'), {
      width: 160,
      render: (ip: string | undefined) => ip || '—',
    })] : []),
    {
      title: t('system.permission.permissionType'),
      key: 'permission',
      width: 168,
      render: (_value: unknown, record: DataPermission) => {
        if (!selectedIds.includes(String(record.id))) {
          return '—';
        }
        return (
          <div className="flex items-center gap-3" onClick={(event) => event.stopPropagation()}>
            <Checkbox checked>
              {t('system.permission.view')}
            </Checkbox>
            <Checkbox
              checked={draft.permission === 'operate'}
              onChange={(event) => setDraft((current) => ({
                ...current,
                permission: event.target.checked ? 'operate' : 'view',
              }))}
            >
              {t('system.permission.operate')}
            </Checkbox>
          </div>
        );
      },
    },
  ];

  return (
    <Modal
      open={open}
      title={title}
      width={760}
      centered
      destroyOnHidden
      okText={t('common.confirm')}
      cancelText={t('common.cancel')}
      onOk={confirm}
      onCancel={onCancel}
    >
      <Tabs
        activeKey={draft.scope}
        onChange={(key) => {
          setMissingInstances(false);
          setDraft((current) => ({ ...current, scope: key === 'all' ? 'all' : 'specific' }));
        }}
        items={[
          {
            key: 'all',
            label: t('system.permission.allInstances'),
            children: (
              <div className="py-2">
                <p className={USER_FORM_NOTICE}>
                  <ExclamationCircleOutlined aria-hidden className={USER_FORM_NOTICE_ICON} />
                  <span>{t('system.permission.allInstancesScope')}</span>
                </p>
                <Radio.Group
                  value={draft.permission}
                  onChange={(event) => setDraft((current) => ({ ...current, permission: event.target.value }))}
                >
                  <Radio value="view">{t('system.permission.viewOnly')}</Radio>
                  <Radio value="operate">{t('system.permission.viewAndOperate')}</Radio>
                </Radio.Group>
              </div>
            ),
          },
          {
            key: 'specific',
            label: t('system.permission.specificInstances'),
            children: (
              <Spin spinning={loading}>
                <div className="mb-3 flex items-center gap-3">
                  <Input.Search
                    allowClear
                    value={query}
                    placeholder={t('system.permission.searchInstance')}
                    onChange={(event) => {
                      const value = event.target.value;
                      setQuery(value);
                      setSelectedPage(1);
                      if (selectedOnly || value) {
                        return;
                      }
                      runSearch('');
                    }}
                    onSearch={(value) => {
                      setSelectedPage(1);
                      if (selectedOnly) {
                        return;
                      }
                      runSearch(value);
                    }}
                    className="min-w-0 flex-1"
                  />
                  <Checkbox
                    className="shrink-0"
                    checked={selectedOnly}
                    onChange={(event) => {
                      setSelectedOnly(event.target.checked);
                      setSelectedPage(1);
                      if (!event.target.checked && query) {
                        runSearch(query);
                      }
                    }}
                  >
                    {t('system.permission.selectedOnly')}
                  </Checkbox>
                  <span className="shrink-0">
                    {t('system.permission.selectedCount', undefined, { count: draft.instances.length })}
                  </span>
                  <Select
                    key={batchKey}
                    className="w-[108px] shrink-0"
                    placeholder={t('system.permission.batchSet')}
                    disabled={draft.instances.length === 0}
                    options={[
                      { value: 'view', label: t('system.permission.viewOnly') },
                      { value: 'operate', label: t('system.permission.viewAndOperate') },
                    ]}
                    onChange={(value: 'view' | 'operate') => {
                      setDraft((current) => ({ ...current, permission: value }));
                      setBatchKey((key) => key + 1);
                    }}
                  />
                  <Button
                    type="link"
                    className="shrink-0 px-0"
                    disabled={draft.instances.length === 0}
                    onClick={() => {
                      setMissingInstances(false);
                      setDraft((current) => ({ ...current, instances: [] }));
                    }}
                  >
                    {t('system.permission.clearSelected')}
                  </Button>
                </div>
                <CustomTable
                  rowKey="id"
                  size="middle"
                  columns={columns}
                  dataSource={tableRows}
                  scroll={tableRows.length > 6 ? { y: 240 } : undefined}
                  rowSelection={{
                    type: 'checkbox',
                    selectedRowKeys: pageSelection(selectedIds, tableRows),
                    onSelect: (record: DataPermission, checked: boolean) => toggle(record, checked),
                    onSelectAll: (checked: boolean, _selected: DataPermission[], changeRows: DataPermission[]) => {
                      changeRows.forEach((row) => toggle(row, checked));
                    },
                  }}
                  pagination={selectedOnly ? {
                    current: currentSelectedPage,
                    pageSize: selectedPageSize,
                    total: selectedVisible.length,
                    showSizeChanger: false,
                    showTotal: (total: number) => `${t('system.permission.total')} ${total} ${t('system.permission.items')}`,
                    onChange: (page: number) => setSelectedPage(page),
                  } : {
                    current: pagination.current || 1,
                    pageSize: pagination.pageSize || 10,
                    total: pagination.total || 0,
                    showSizeChanger: false,
                    showTotal: (total: number) => `${t('system.permission.total')} ${total} ${t('system.permission.items')}`,
                    onChange: (page: number, pageSize: number) => onTableChange({
                      current: page,
                      pageSize,
                      total: pagination.total,
                      query,
                    }),
                  }}
                />
                {missingInstances ? (
                  <p className="mt-2 text-xs text-[var(--color-danger)]" role="alert">
                    {t('system.permission.pickInstancesRequired')}
                  </p>
                ) : null}
              </Spin>
            ),
          },
        ]}
      />
    </Modal>
  );
};

export default GrantDialog;
