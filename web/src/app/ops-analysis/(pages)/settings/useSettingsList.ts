import { useEffect, useState } from 'react';
import { message, Modal } from 'antd';
import type { TablePaginationConfig } from 'antd/es/table';
import { useTranslation } from '@/utils/i18n';

interface ListQuery {
  page: number;
  page_size: number;
  name?: string;
  search?: string;
  source_type?: string;
}

interface ListOptions<Row> {
  list: (params: ListQuery) => Promise<{ items: Row[]; count: number }>;
  listError: string;
  searchField: 'name' | 'search';
  sourceType?: string;
  remove: (id: number) => Promise<unknown>;
  afterDelete?: () => Promise<unknown>;
  deleteError?: string;
}

export function useSettingsList<Row extends { id: number }>({
  list, listError, searchField, sourceType, remove, afterDelete, deleteError,
}: ListOptions<Row>) {
  const { t } = useTranslation();
  // 仅提交搜索时更新关键字，翻页、切换类型和刷新都保留未提交的输入。
  const [searchValue, setSearchValue] = useState('');
  const [keyword, setKeyword] = useState('');
  const [rows, setRows] = useState<Row[]>([]);
  const [loading, setLoading] = useState(true);
  const [pagination, setPagination] = useState({ current: 1, total: 0, pageSize: 20 });
  const { current, pageSize } = pagination;

  const load = async (page = current, size = pageSize, key = keyword, type = sourceType) => {
    setLoading(true);
    try {
      const params: ListQuery = { page, page_size: size };
      if (key && key.trim()) params[searchField] = key.trim();
      if (type) params.source_type = type;
      const { items, count } = await list(params);
      if (Array.isArray(items)) {
        setRows(items);
        setPagination({ current: page, pageSize: size, total: count || 0 });
      }
    } catch (error) {
      console.error(listError, error);
      setRows([]);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    load();
  }, [current, pageSize]);

  const firstPage = (key = keyword, type = sourceType) => {
    setPagination((prev) => ({ ...prev, current: 1 }));
    load(1, pageSize, key, type);
  };

  const onSearch = (value = searchValue) => {
    setKeyword(value);
    setSearchValue(value);
    firstPage(value);
  };

  const onChange = (pg: TablePaginationConfig) => {
    const page = pg.current || 1;
    const size = pg.pageSize || 20;
    setPagination((prev) => ({ ...prev, current: page, pageSize: size }));
    load(page, size);
  };

  const confirmDelete = (row: Row) => {
    Modal.confirm({
      title: t('common.delConfirm'),
      content: t('common.delConfirmCxt'),
      okText: t('common.confirm'),
      cancelText: t('common.cancel'),
      okButtonProps: { danger: true },
      centered: true,
      onOk: async () => {
        try {
          await remove(row.id);
          message.success(t('opsAnalysis.successfullyDeleted'));
          if (afterDelete) await afterDelete();
          if (current > 1 && rows.length === 1) {
            setPagination((prev) => ({ ...prev, current: prev.current - 1 }));
            load(current - 1);
          } else {
            load();
          }
        } catch (error) {
          const reason = error as Error;
          message.error(deleteError ? reason?.message || t(deleteError) : reason.message);
        }
      },
    });
  };

  return {
    listProps: {
      searchValue,
      onSearchValueChange: setSearchValue,
      onSearch,
      onSearchClear: () => onSearch(''),
      dataSource: rows,
      rowKey: 'id',
      pagination,
      tableLoading: loading,
      tableProps: { onChange },
    },
    reload: () => load(),
    filterByType: (type: string) => firstPage(keyword, type),
    setRows,
    confirmDelete,
  };
}
