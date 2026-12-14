'use client';

import React, { useMemo, useState } from 'react';
import { Input } from 'antd';
import OperateModal from '@/components/operate-modal';
import CustomTable from '@/components/custom-table';
import EllipsisWithTooltip from '@/components/ellipsis-with-tooltip';
import { useTranslation } from '@/utils/i18n';
import type { InstanceItem } from '@/app/monitor/types/search';
import {
  getInstanceSelectLabel,
  getInstanceSelectTooltip,
  matchInstanceBatchFilter,
} from './searchQueryLogic';

const DEFAULT_PAGE_SIZE = 20;
const PAGE_SIZE_OPTIONS = ['10', '20', '50', '100'];

interface InstanceBatchSelectModalProps {
  instances: InstanceItem[];
  loading?: boolean;
  selectedIds: string[];
  onConfirm: (instanceIds: string[]) => void;
  onCancel: () => void;
}

const InstanceBatchSelectModal: React.FC<InstanceBatchSelectModalProps> = ({
  instances,
  loading = false,
  selectedIds,
  onConfirm,
  onCancel,
}) => {
  const { t } = useTranslation();
  const [keyword, setKeyword] = useState('');
  const [draftIds, setDraftIds] = useState<string[]>(() => [...selectedIds]);
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(DEFAULT_PAGE_SIZE);
  const filtered = useMemo(
    () => instances.filter((item) => matchInstanceBatchFilter(keyword, item)),
    [instances, keyword]
  );
  const pageCount = Math.max(1, Math.ceil(filtered.length / pageSize));
  const currentPage = Math.min(page, pageCount);
  const pageRows = filtered.slice(
    (currentPage - 1) * pageSize,
    currentPage * pageSize
  );

  return (
    <OperateModal
      open
      title={t('monitor.search.batchSelectTitle')}
      width={720}
      destroyOnHidden
      okText={t('common.confirm')}
      cancelText={t('common.cancel')}
      onOk={() => onConfirm(draftIds)}
      onCancel={onCancel}
    >
      <div className="mb-4 flex justify-end">
        <Input
          allowClear
          value={keyword}
          className="w-80"
          placeholder={t('monitor.search.batchSelectKeyword')}
          aria-label={t('monitor.search.batchSelectKeyword')}
          onChange={(event) => {
            setKeyword(event.target.value);
            setPage(1);
          }}
        />
      </div>
      <CustomTable
        size="small"
        rowKey="instance_id"
        loading={loading}
        columns={[
          {
            title: t('monitor.source'),
            dataIndex: 'instance_name',
            key: 'name',
            render: (_value: string, record: InstanceItem) => (
              <EllipsisWithTooltip
                text={getInstanceSelectLabel(record)}
                tooltip={getInstanceSelectTooltip(record)}
                className="truncate text-sm text-[var(--color-text-1)]"
              />
            ),
          },
          {
            title: t('monitor.instance'),
            dataIndex: 'instance_id',
            key: 'instance_id',
          },
        ]}
        dataSource={pageRows}
        scroll={{ y: 320 }}
        pagination={{
          current: currentPage,
          pageSize,
          total: filtered.length,
          showSizeChanger: true,
          pageSizeOptions: PAGE_SIZE_OPTIONS,
          onChange: (nextPage, nextSize) => {
            setPage(nextPage);
            setPageSize(nextSize);
          },
        }}
        rowSelection={{
          selectedRowKeys: draftIds,
          preserveSelectedRowKeys: true,
          onSelect: (record: InstanceItem, selected: boolean) => {
            setDraftIds((current) => {
              if (selected) {
                return current.includes(record.instance_id)
                  ? current
                  : [...current, record.instance_id];
              }
              return current.filter((id) => id !== record.instance_id);
            });
          },
          onSelectAll: (
            selected: boolean,
            _selectedRows: InstanceItem[],
            changeRows: InstanceItem[]
          ) => {
            const changeIds = new Set(changeRows.map((row) => row.instance_id));
            setDraftIds((current) => {
              if (selected) {
                const next = new Set(current);
                changeIds.forEach((id) => next.add(id));
                return Array.from(next);
              }
              return current.filter((id) => !changeIds.has(id));
            });
          },
        }}
      />
    </OperateModal>
  );
};

export default InstanceBatchSelectModal;
