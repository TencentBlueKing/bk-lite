import { useState, type ChangeEvent } from 'react';
import { message } from 'antd';
import type { Dayjs } from 'dayjs';
import type { Pagination } from '@/types';
import { useTranslation } from '@/utils/i18n';
import { createPagination } from '@/utils/pagination';

export interface OperationLogFilters {
  operator?: string;
  type?: string;
  message: string;
  dateRange: [Dayjs | null, Dayjs | null] | null;
}

export function useOperationLogTable<Row, Filters extends OperationLogFilters = OperationLogFilters>(
  initialFilters: Filters,
  query: (params: Filters & Pagination) => Promise<{ items: Row[]; count: number }>
) {
  const { t } = useTranslation();
  const [filters, setFilters] = useState(initialFilters);
  const [pagination, setPagination] = useState(createPagination(20));
  const [dataSource, setDataSource] = useState<Row[]>([]);
  const [loading, setLoading] = useState(false);
  const [loadError, setLoadError] = useState(false);
  // 翻页和导出沿用已提交的条件，搜索框里还没确认的文字只在本地保留。
  const [draft, setDraft] = useState(initialFilters.message);

  async function load(params: Filters & Pagination = { ...pagination, ...filters }) {
    try {
      setLoading(true);
      const data = await query(params);
      setLoadError(false);
      setDataSource(data.items || []);
      setPagination(prev => ({ ...prev, total: data.count || 0 }));
    } catch {
      setLoadError(true);
      message.error(t('common.loadListFailed'));
      return { data: [], total: 0, success: false };
    } finally {
      setLoading(false);
    }
  }

  function handleFilterChange<Key extends keyof Filters>(key: Key, value: Filters[Key]) {
    setFilters(prev => ({ ...prev, [key]: value }));
    setPagination(prev => ({ ...prev, current: 1 }));
    void load({ ...filters, ...pagination, [key]: value, current: 1 });
  }

  function onChange(next: Pagination) {
    setPagination(next);
    void load({ ...pagination, ...filters, ...next });
  }

  const searchProps = {
    value: draft,
    onChange: (event: ChangeEvent<HTMLInputElement>) => setDraft(event.target.value),
    onSearch: (value = draft) => {
      setDraft(value);
      handleFilterChange('message', value);
    },
  };

  return {
    filters, handleFilterChange, load, loadError, searchProps,
    tableProps: { dataSource, loading, pagination, onChange },
  };
}
