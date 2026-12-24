'use client';

import React, { useMemo, useState } from 'react';
import { Alert, Button } from 'antd';
import KeywordSearch from '@/components/keyword-search';
import OperateModal from '@/components/operate-modal';
import CustomTable from '@/components/custom-table';
import EllipsisWithTooltip from '@/components/ellipsis-with-tooltip';
import { useTranslation } from '@/utils/i18n';
import type { InstanceItem } from '@/app/monitor/types/search';
import {
  SEARCH_INSTANCE_SELECTION_LIMIT,
  getInstanceSelectLabel,
  getInstanceSelectTooltip,
  matchInstanceBatchFilter,
  mergeInstanceSelection,
  removeInstanceSelection,
} from './searchQueryLogic';

const DEFAULT_PAGE_SIZE = 20;
const PAGE_SIZE_OPTIONS = ['10', '20', '50', '100'];
/** 少于此行数时按内容撑开，避免一行数据也占满固定表体。 */
const COMPACT_ROW_LIMIT = 8;
const TABLE_BODY_MAX = 320;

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
  const [appliedKeyword, setAppliedKeyword] = useState('');
  const [draftIds, setDraftIds] = useState<string[]>(() => [...selectedIds]);
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(DEFAULT_PAGE_SIZE);
  const filtered = useMemo(
    () => instances.filter((item) => matchInstanceBatchFilter(appliedKeyword, item)),
    [instances, appliedKeyword]
  );
  const pageCount = Math.max(1, Math.ceil(filtered.length / pageSize));
  const currentPage = Math.min(page, pageCount);
  const pageRows = filtered.slice(
    (currentPage - 1) * pageSize,
    currentPage * pageSize
  );
  const hitIds = filtered.map((item) => item.instance_id);
  const pageIds = pageRows.map((item) => item.instance_id);
  const draftIdSet = new Set(draftIds);
  const pageFullySelected =
    pageIds.length > 0 && pageIds.every((id) => draftIdSet.has(id));
  const showSelectionHint =
    appliedKeyword.trim().length > 0 &&
    hitIds.length > pageIds.length &&
    pageFullySelected;
  const mergedSelectionCount = mergeInstanceSelection(draftIds, hitIds).length;
  const allHitsSelected =
    hitIds.length > 0 && hitIds.every((id) => draftIdSet.has(id));
  const selectionOverLimit =
    mergedSelectionCount > SEARCH_INSTANCE_SELECTION_LIMIT;

  return (
    <OperateModal
      open
      title={t('monitor.search.batchSelectTitle')}
      width={480}
      destroyOnHidden
      okText={t('common.confirm')}
      cancelText={t('common.cancel')}
      onOk={() => onConfirm(draftIds)}
      onCancel={onCancel}
    >
      <div className="mb-3">
        <KeywordSearch
          allowClear
          value={keyword}
          className="w-full"
          placeholder={t('monitor.search.batchSelectKeyword')}
          aria-label={t('monitor.search.batchSelectKeyword')}
          onChange={(event) => setKeyword(event.target.value)}
          onSearch={(value) => {
            setKeyword(value);
            setAppliedKeyword(value);
            setPage(1);
          }}
        />
      </div>
      {showSelectionHint ? (
        <Alert
          className="mb-3"
          showIcon
          type={
            !allHitsSelected && selectionOverLimit ? 'warning' : 'info'
          }
          message={
            allHitsSelected ? (
              <span className="inline-flex flex-wrap items-center gap-1">
                <span>
                  {t(
                    'monitor.search.batchSelectAllResultsSelected',
                    '已选择全部 {count} 个搜索结果。',
                    { count: hitIds.length }
                  )}
                </span>
                <Button
                  type="link"
                  size="small"
                  htmlType="button"
                  className="h-auto px-0"
                  onClick={() =>
                    setDraftIds((current) =>
                      removeInstanceSelection(current, hitIds)
                    )
                  }
                >
                  {t(
                    'monitor.search.batchSelectClearResults',
                    '取消选择这些结果'
                  )}
                </Button>
              </span>
            ) : selectionOverLimit ? (
              t(
                'monitor.search.batchSelectOverLimit',
                '命中 {hitCount} 个，全选后共 {total} 个，超过单次查询上限 {limit}，请缩小关键词',
                {
                  hitCount: hitIds.length,
                  total: mergedSelectionCount,
                  limit: SEARCH_INSTANCE_SELECTION_LIMIT,
                }
              )
            ) : (
              <span className="inline-flex flex-wrap items-center gap-1">
                <span>
                  {t(
                    'monitor.search.batchSelectPageSelected',
                    '已选择本页 {count} 个。',
                    { count: pageIds.length }
                  )}
                </span>
                <Button
                  type="link"
                  size="small"
                  htmlType="button"
                  className="h-auto px-0"
                  onClick={() =>
                    setDraftIds((current) =>
                      mergeInstanceSelection(current, hitIds)
                    )
                  }
                >
                  {t(
                    'monitor.search.batchSelectAllResults',
                    '全选全部 {count} 个搜索结果',
                    { count: hitIds.length }
                  )}
                </Button>
              </span>
            )
          }
        />
      ) : null}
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
        ]}
        dataSource={pageRows}
        scroll={
          pageRows.length > COMPACT_ROW_LIMIT
            ? { y: TABLE_BODY_MAX }
            : { y: 'auto' }
        }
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
