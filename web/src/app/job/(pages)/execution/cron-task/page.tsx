'use client';

import React, { useEffect, useState, useCallback, useRef } from 'react';
import {
  Button,
  Drawer,
  Spin,
  Switch,
  Table,
  message,
  Popconfirm,
  Tag,
  Tooltip,
} from 'antd';
import CompactEmptyState from '@/components/compact-empty-state';
import { PlusOutlined } from '@ant-design/icons';
import CustomTable from '@/components/custom-table';
import ExecutionStatusBadge from '@/components/execution-status-badge';
import { useTranslation } from '@/utils/i18n';
import useApiClient from '@/utils/request';
import { describeCron } from '@/app/job/utils/scheduleDescription';
import useJobApi from '@/app/job/api';
import { JobRecord, JobRecordStatus, ScheduledTask } from '@/app/job/types';
import { ColumnItem } from '@/types';
import SearchActionBar from '@/components/search-action-bar';
import TopSection from '@/components/top-section';
import Permission from '@/components/permission';
import OrganizationTags, { getOrganizationColumnWidth } from '@/app/job/components/organization-tags';
import { useRouter, useSearchParams } from 'next/navigation';
import { RECORD_ENTRY, recordDetailHref } from '@/app/job/utils/record-return';
import dayjs from 'dayjs';

const CronTaskPage = () => {
  const { t } = useTranslation();
  const router = useRouter();
  const searchParams = useSearchParams();
  const { isLoading: isApiReady } = useApiClient();
  const {
    getScheduledTaskList,
    getScheduledTaskDetail,
    getJobRecordList,
    patchScheduledTask,
    deleteScheduledTask,
    runScheduledTaskNow,
  } = useJobApi();

  const [data, setData] = useState<ScheduledTask[]>([]);
  const [loading, setLoading] = useState(true);
  const [searchKey, setSearchKey] = useState('');
  const [togglingIds, setTogglingIds] = useState<Set<number>>(new Set());
  const [pagination, setPagination] = useState({
    current: 1,
    total: 0,
    pageSize: 20,
  });
  const [recordsTask, setRecordsTask] = useState<ScheduledTask | null>(null);
  const [records, setRecords] = useState<JobRecord[]>([]);
  const [recordsLoading, setRecordsLoading] = useState(false);
  const [recordsFailed, setRecordsFailed] = useState(false);
  const [recordsPage, setRecordsPage] = useState(1);
  const [recordsTotal, setRecordsTotal] = useState(0);
  const recordsPageSize = 10;
  const recordsRequestSeq = useRef(0);

  const fetchData = useCallback(
    async (fetchParams: { keyword?: string; current?: number; pageSize?: number } = {}) => {
      setLoading(true);
      try {
        const keyword = (fetchParams.keyword ?? searchKey).trim();
        const queryParams: Record<string, unknown> = {
          page: fetchParams.current ?? pagination.current,
          page_size: fetchParams.pageSize ?? pagination.pageSize,
        };
        if (keyword) {
          queryParams.name = keyword;
        }
        const res = await getScheduledTaskList(queryParams as any);
        setData(res.items || []);
        setPagination((prev) => ({
          ...prev,
          total: res.count || 0,
        }));
      } finally {
        setLoading(false);
      }
    },
    [searchKey, pagination.current, pagination.pageSize]
  );

  useEffect(() => {
    if (!isApiReady) {
      fetchData();
    }
  }, [isApiReady]);

  useEffect(() => {
    if (!isApiReady) {
      fetchData();
    }
  }, [pagination.current, pagination.pageSize]);

  useEffect(() => {
    const recordsId = searchParams.get('records');
    if (isApiReady || !recordsId || !/^\d+$/.test(recordsId)) {
      return;
    }
    let cancelled = false;
    void getScheduledTaskDetail(Number(recordsId))
      .then((task) => {
        if (!cancelled) {
          void loadRecords(task, 1);
        }
      })
      .catch(() => {
        if (!cancelled) {
          setRecordsFailed(true);
        }
      });
    return () => {
      cancelled = true;
    };
  }, [isApiReady, searchParams]);

  const handleSearch = useCallback((value: string) => {
    setSearchKey(value);
    setPagination((prev) => ({ ...prev, current: 1 }));
    fetchData({ keyword: value, current: 1 });
  }, [fetchData]);

  const handleTableChange = (pag: any) => {
    setPagination(pag);
  };

  const handleToggleStatus = async (record: ScheduledTask) => {
    setTogglingIds((prev) => new Set(prev).add(record.id));
    try {
      await patchScheduledTask(record.id, { is_enabled: !record.is_enabled });
      message.success(t(record.is_enabled ? 'job.taskDisabled' : 'job.taskEnabled'));
      fetchData();
    } catch {
      // error handled by interceptor
    } finally {
      setTogglingIds((prev) => {
        const next = new Set(prev);
        next.delete(record.id);
        return next;
      });
    }
  };

  const handleDelete = async (record: ScheduledTask) => {
    await deleteScheduledTask(record.id);
    message.success(t('job.scheduledTask'));
    fetchData();
  };

  const handleRunNow = async (id: number) => {
    try {
      await runScheduledTaskNow(id);
      message.success(t('job.taskTriggered'));
      fetchData();
    } catch {
      // error handled by interceptor
    }
  };

  const handleEdit = (record: ScheduledTask) => {
    router.push(`/job/execution/cron-task/edit?id=${record.id}`);
  };

  const loadRecords = async (record: ScheduledTask, page: number) => {
    const requestId = ++recordsRequestSeq.current;
    setRecordsTask(record);
    setRecordsLoading(true);
    setRecordsFailed(false);
    try {
      const res = await getJobRecordList({
        scheduled_task: record.id,
        page,
        page_size: recordsPageSize,
      });
      if (requestId !== recordsRequestSeq.current) return;
      setRecords(res.items || res.results || []);
      setRecordsTotal(res.count || 0);
      setRecordsPage(page);
    } catch {
      if (requestId !== recordsRequestSeq.current) return;
      setRecords([]);
      setRecordsTotal(0);
      setRecordsFailed(true);
    } finally {
      if (requestId === recordsRequestSeq.current) {
        setRecordsLoading(false);
      }
    }
  };

  const handleViewRecords = (record: ScheduledTask) => {
    setRecords([]);
    setRecordsTotal(0);
    setRecordsPage(1);
    setRecordsFailed(false);
    void loadRecords(record, 1);
  };

  const closeRecordsDrawer = () => {
    recordsRequestSeq.current += 1;
    setRecordsTask(null);
    setRecordsLoading(false);
    setRecordsFailed(false);
    if (searchParams.get('records')) {
      router.replace('/job/execution/cron-task');
    }
  };

  const openRecordDetail = (id: number) => {
    if (!recordsTask) return;
    router.push(recordDetailHref(id, RECORD_ENTRY.cronTask, {
      scheduled_task: String(recordsTask.id),
      task_name: recordsTask.name,
    }));
  };

  const getExecutionStatusLabel = (status: JobRecordStatus | string) => {
    const labels: Record<string, string> = {
      pending: t('job.statusPending'),
      running: t('job.statusRunning'),
      success: t('job.statusSuccess'),
      failed: t('job.statusFailed'),
      timeout: t('job.statusTimeout'),
      cancelled: t('job.statusCanceled'),
      cancelling: t('job.statusCancelling'),
    };
    return labels[status] || status;
  };

  const handleCreate = () => {
    router.push('/job/execution/cron-task/create');
  };

  const formatTime = (timeStr: string | null) => {
    if (!timeStr) return '-';
    return dayjs(timeStr).format('YYYY-MM-DD HH:mm:ss');
  };

  const getTriggerLabel = (record: JobRecord) => {
    const source = record.trigger_source || record.source;
    if (source === 'scheduled') return t('job.triggerAutomatic');
    return t('job.triggerManualNow');
  };

  const recordColumns: ColumnItem[] = [
    {
      title: t('job.executionTime'),
      dataIndex: 'created_at',
      key: 'created_at',
      width: 190,
      render: (text: string) => <span>{formatTime(text)}</span>,
    },
    {
      title: t('job.triggerMethod'),
      dataIndex: 'trigger_source',
      key: 'trigger_source',
      width: 160,
      render: (_: unknown, record: JobRecord) => <span>{getTriggerLabel(record)}</span>,
    },
    {
      title: t('job.executionStatus'),
      dataIndex: 'status',
      key: 'status',
      width: 120,
      render: (value: JobRecordStatus) => (
        <ExecutionStatusBadge status={value} label={getExecutionStatusLabel(value)} />
      ),
    },
  ];

  const columns: ColumnItem[] = [
    {
      title: t('job.taskName'),
      dataIndex: 'name',
      key: 'name',
      width: 200,
    },
    {
      title: t('job.jobType'),
      dataIndex: 'job_type_display',
      key: 'job_type',
      width: 120,
      render: (text: string, record: ScheduledTask) => {
        const colorMap: Record<string, string> = {
          script: 'blue',
          playbook: 'purple',
          file: 'green',
        };
        return <Tag color={colorMap[record.job_type] || 'default'}>{text}</Tag>;
      },
    },
    {
      title: t('job.organization'),
      dataIndex: 'team_name',
      key: 'team_name',
      width: getOrganizationColumnWidth(data),
      render: (_: unknown, record: ScheduledTask) => <OrganizationTags names={record.team_name} />,
    },
    {
      title: t('job.executionStrategy'),
      dataIndex: 'cron_expression',
      key: 'schedule',
      width: 220,
      render: (text: string, record: ScheduledTask) => {
        if (record.schedule_type === 'once') {
          return record.scheduled_time
            ? t('job.scheduleOnce', undefined, { time: formatTime(record.scheduled_time) })
            : '-';
        }
        if (!text?.trim()) return '-';
        return (
          <Tooltip title={text}>
            <span>{describeCron(text, t)}</span>
          </Tooltip>
        );
      },
    },
    {
      title: t('job.enableStatus'),
      dataIndex: 'is_enabled',
      key: 'is_enabled',
      width: 80,
      render: (value: boolean, record: ScheduledTask) => (
        <Permission requiredPermissions={['Edit']}>
          <Switch
            checked={value}
            onChange={() => handleToggleStatus(record)}
            size="small"
            loading={togglingIds.has(record.id)}
            disabled={togglingIds.has(record.id)}
          />
        </Permission>
      ),
    },
    {
      title: t('job.lastExecution'),
      dataIndex: 'last_execution_at',
      key: 'last_execution_at',
      width: 260,
      render: (_: string | null, record: ScheduledTask) => {
        if (!record.last_execution_at) {
          return <span>{t('job.noLastExecution')}</span>;
        }
        return (
          <div className="flex items-center gap-2">
            <span>{formatTime(record.last_execution_at)}</span>
            {record.last_execution_status ? (
              <ExecutionStatusBadge
                status={record.last_execution_status}
                label={getExecutionStatusLabel(record.last_execution_status)}
              />
            ) : null}
          </div>
        );
      },
    },
    {
      title: t('job.nextRunTime'),
      dataIndex: 'next_run_at',
      key: 'next_run_at',
      width: 180,
      render: (text: string | null, record: ScheduledTask) => {
        if (!record.is_enabled) return <span>-</span>;
        return <span>{formatTime(text)}</span>;
      },
    },
    {
      title: t('job.operation'),
      dataIndex: 'action',
      key: 'action',
      width: 280,
      fixed: 'right',
      render: (_: unknown, record: ScheduledTask) => (
        <div className="flex items-center gap-3">
          <Permission requiredPermissions={['Edit']}>
            <a
              className="text-[var(--color-primary)] cursor-pointer"
              onClick={() => handleEdit(record)}
            >
              {t('job.editRule')}
            </a>
          </Permission>
          <a
            className="text-[var(--color-primary)] cursor-pointer"
            onClick={() => handleViewRecords(record)}
          >
            {t('job.executionRecords')}
          </a>
          {record.is_enabled && (
            <Permission requiredPermissions={['Edit']}>
              <a
                className="text-[var(--color-primary)] cursor-pointer"
                onClick={() => handleRunNow(record.id)}
              >
                {t('job.runNow')}
              </a>
            </Permission>
          )}
          <Permission requiredPermissions={['Delete']}>
            <Popconfirm
              title={t('job.scheduledTask')}
              description={t('job.deleteTaskConfirm')}
              okText={t('job.confirm')}
              cancelText={t('job.cancel')}
              okButtonProps={{ danger: true }}
              onConfirm={() => handleDelete(record)}
            >
              <a className="text-red-500 cursor-pointer">
                {t('job.deleteRule')}
              </a>
            </Popconfirm>
          </Permission>
        </div>
      ),
    },
  ];

  return (
    <div className="w-full h-full flex flex-col">
      <TopSection
        title={t('job.scheduledTask')}
        content={t('job.scheduledTaskDesc')}
        className="mb-2 shrink-0"
      />
      <p className="mb-4 shrink-0 px-1 text-xs leading-snug text-[var(--color-text-3)]">
        {t('job.includeSubgroupsPageNote')}
      </p>

      {/* Table Section */}
      <div className="flex min-h-0 flex-1 flex-col rounded-lg border border-[var(--color-border-1)] bg-[var(--color-bg-1)] px-6 py-6">
        <SearchActionBar
          searchProps={{
            placeholder: t('common.search'),
            allowClear: true,
            value: searchKey,
            onChange: (event) => setSearchKey(event.target.value),
            onSearch: handleSearch,
          }}
          actions={(
            <Permission requiredPermissions={['Add']}>
              <Button
                type="primary"
                icon={<PlusOutlined />}
                onClick={handleCreate}
              >
                {t('common.new')}
              </Button>
            </Permission>
          )}
        />

        {/* Table */}
        <div className="flex-1 min-h-0">
          <CustomTable
            columns={columns}
            dataSource={data}
            loading={loading}
            rowKey="id"
            pagination={{
              ...pagination,
              onChange: (current, pageSize) => handleTableChange({ current, pageSize, total: pagination.total }),
            }}
          />
        </div>
      </div>

      <Drawer
        title={recordsTask?.name || t('job.executionRecords')}
        placement="right"
        width={720}
        open={recordsTask !== null}
        onClose={closeRecordsDrawer}
        destroyOnHidden
      >
        {recordsLoading ? (
          <div className="flex items-center justify-center py-16">
            <Spin />
          </div>
        ) : recordsFailed ? (
          <CompactEmptyState description={t('common.loadFailed')} />
        ) : records.length === 0 ? (
          <CompactEmptyState description={t('job.noLastExecution')} />
        ) : (
          <Table<JobRecord>
            columns={recordColumns}
            dataSource={records}
            loading={recordsLoading}
            rowKey="id"
            size="middle"
            scroll={{ y: 360 }}
            pagination={{
              current: recordsPage,
              pageSize: recordsPageSize,
              total: recordsTotal,
              showSizeChanger: false,
              onChange: (page) => {
                if (recordsTask) void loadRecords(recordsTask, page);
              },
            }}
            onRow={(record) => ({
              onClick: () => openRecordDetail(record.id),
              style: { cursor: 'pointer' },
            })}
          />
        )}
      </Drawer>
    </div>
  );
};

export default CronTaskPage;
