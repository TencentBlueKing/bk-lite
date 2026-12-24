import { useState, type Key } from 'react';
import { message } from 'antd';
import type { TableRowSelection } from 'antd/es/table/interface';
import dayjs from 'dayjs';
import { triggerDetachedBlobDownload } from '@/utils/downloadBlob';

interface LogPage<Row> {
  items?: Row[];
  count?: number;
}

type ExportParams = Record<string, unknown>;

export function useAuditLogTable<Row>(initialPageSize: number, t: (key: string) => string) {
  const [rows, setRows] = useState<Row[]>([]);
  const [loading, setLoading] = useState(false);
  const [pageInfo, setPageInfo] = useState({ current: 1, pageSize: initialPageSize, total: 0 });
  const [selectedRowKeys, setSelectedRowKeys] = useState<Key[]>([]);
  const [exporting, setExporting] = useState(false);
  const [detailRecord, setDetailRecord] = useState<Row | null>(null);

  const loadPage = async (
    page: number,
    pageSize: number,
    request: () => Promise<LogPage<Row>>,
    onError: (error: unknown) => void,
  ) => {
    setLoading(true);
    try {
      const response = await request();
      setRows(response.items || []);
      setPageInfo({ current: page, pageSize, total: response.count || 0 });
    } catch (error) {
      onError(error);
    } finally {
      setLoading(false);
    }
  };

  const pagination = {
    ...pageInfo,
    showSizeChanger: true,
    showQuickJumper: true,
    showTotal: (total: number) => `${t('common.total')} ${total} ${t('common.items')}`,
  };

  const rowSelection: TableRowSelection<Row> = {
    selectedRowKeys,
    onChange: (keys) => setSelectedRowKeys(keys),
  };

  const exportRows = async (
    request: (params: ExportParams) => Promise<Blob>,
    buildParams: () => ExportParams,
    prefix: string,
  ) => {
    try {
      setExporting(true);
      const payload = selectedRowKeys.length ? { selected_ids: selectedRowKeys } : buildParams();
      const blob = await request(payload);
      triggerDetachedBlobDownload(blob, () => `${prefix}_${dayjs().format('YYYYMMDD_HHmmss')}.xlsx`);
      message.success(t('common.exportSuccess'));
    } catch (error) {
      console.error('Export failed:', error);
      message.error(t('system.security.exportFailed'));
    } finally {
      setExporting(false);
    }
  };

  return {
    rows,
    loading,
    pagination,
    loadPage,
    rowSelection,
    exporting,
    exportRows,
    detailRecord,
    openDetail: (record: Row) => setDetailRecord(record),
    closeDetail: () => setDetailRecord(null),
    setPage: (current: number, pageSize: number) =>
      setPageInfo((prev) => ({ ...prev, current, pageSize })),
  };
}
