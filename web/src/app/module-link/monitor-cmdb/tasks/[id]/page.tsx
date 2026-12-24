'use client';

import { confirmCentered } from '@/utils/confirmCentered';
import React, { useMemo, useState } from 'react';
import { Button, Card, Space, Table, message } from 'antd';
import type { ColumnsType } from 'antd/es/table';
import { useParams } from 'next/navigation';
import { useTranslation } from '@/utils/i18n';
import {
  useModuleLinkApi,
  type MonitorCmdbTask,
  type MonitorCmdbTaskItem,
} from '@/app/module-link/api';
import { groupLinkTaskItems, useLinkTask } from '@/app/module-link/useLinkTask';
import MonitorCmdbBindModal from '@/app/module-link/MonitorCmdbBindModal';

const STATUS_SECTIONS = [
  { status: 'not_found', label: 'ModuleLink.reverseNotFound', hint: 'ModuleLink.reverseNotFoundHint' },
  { status: 'conflict', label: 'ModuleLink.statusConflict' },
  { status: 'ok', label: 'ModuleLink.statusOk', hint: 'ModuleLink.reverseOkHint' },
  { status: 'already_linked', label: 'ModuleLink.statusAlreadyLinked', hint: 'ModuleLink.reverseAlreadyLinkedHint' },
  { status: 'failed', label: 'ModuleLink.statusFailed' },
  { status: 'skipped_model', label: 'ModuleLink.statusSkipped' },
] as const;

const MonitorCmdbTaskPage = () => {
  const { t } = useTranslation();
  const params = useParams();
  const taskId = String(params?.id || '');
  const { getMonitorCmdbTask, cancelMonitorCmdbTask, createMissingCmdbItems } =
    useModuleLinkApi();
  const { task, setTask, loading, loadTask, handleCancel } = useLinkTask<MonitorCmdbTask>(
    taskId, getMonitorCmdbTask, cancelMonitorCmdbTask,
  );
  const [creating, setCreating] = useState(false);
  const [selectedNotFound, setSelectedNotFound] = useState<string[]>([]);
  const [selectedRetry, setSelectedRetry] = useState<string[]>([]);
  const [bindItem, setBindItem] = useState<MonitorCmdbTaskItem | null>(null);

  const sections = groupLinkTaskItems(STATUS_SECTIONS, task?.items || [], task?.summary || {});

  const columns: ColumnsType<MonitorCmdbTaskItem> = useMemo(
    () => [
      { title: t('ModuleLink.instName'), dataIndex: 'inst_name', ellipsis: true },
      { title: t('ModuleLink.model'), dataIndex: 'model_id', width: 140 },
      { title: t('ModuleLink.ip'), dataIndex: 'ip', width: 140 },
      { title: t('ModuleLink.monitorId'), dataIndex: 'monitor_id', ellipsis: true },
      { title: t('ModuleLink.cmdbId'), dataIndex: 'cmdb_id', ellipsis: true },
      { title: t('ModuleLink.rowMessage'), dataIndex: 'message', ellipsis: true },
    ],
    [t],
  );

  const handleRetryBind = (itemIds: string[]) => {
    if (!itemIds.length) {
      message.warning(t('ModuleLink.selectRetryBind'));
      return;
    }
    confirmCentered(t, {
      title: t('ModuleLink.retryBindConfirm'),
      onOk: async () => {
        setCreating(true);
        try {
          const data = await createMissingCmdbItems(taskId, itemIds);
          setTask(data);
          setSelectedRetry([]);
          message.success(t('ModuleLink.createMissingSuccess'));
        } catch {
          message.error(t('ModuleLink.loadFailed'));
        } finally {
          setCreating(false);
        }
      },
    });
  };

  const handleCreateMissing = () => {
    if (!selectedNotFound.length) {
      message.warning(t('ModuleLink.selectNotFound'));
      return;
    }
    confirmCentered(t, {
      title: t('ModuleLink.createMissingConfirm'),
      onOk: async () => {
        setCreating(true);
        try {
          const data = await createMissingCmdbItems(taskId, selectedNotFound);
          setTask(data);
          setSelectedNotFound([]);
          message.success(t('ModuleLink.createMissingSuccess'));
        } catch {
          message.error(t('ModuleLink.loadFailed'));
        } finally {
          setCreating(false);
        }
      },
    });
  };

  return (
    <div className="flex h-full min-h-0 flex-col gap-4 overflow-auto bg-[var(--color-bg-1)] p-5">
      <div className="flex items-start justify-between gap-4">
        <div>
          <h1 className="m-0 text-lg font-semibold text-[var(--color-text-1)]">
            {t('ModuleLink.reverseTitle')}
          </h1>
          <p className="mt-1 mb-0 text-[var(--color-text-2)]">
            {t('ModuleLink.reverseSubtitle')}
          </p>
        </div>
        <Space>
          <Button onClick={() => void loadTask()} loading={loading}>
            {t('ModuleLink.refresh')}
          </Button>
          <Button danger disabled={!task || task.status === 'cancelled'} onClick={handleCancel}>
            {t('ModuleLink.cancel')}
          </Button>
        </Space>
      </div>
      {sections.length > 0 ? (
        <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-4">
          {sections.map(({ status, label, count }) => (
            <Card key={status} size="small">
              <div className="text-[var(--color-text-3)]">{t(label)}</div>
              <div className="text-xl font-semibold text-[var(--color-text-1)]">
                {count}
              </div>
            </Card>
          ))}
        </div>
      ) : null}
      {sections.map(({ status, label, hint, rows }) => {
        const hintText = hint ? t(hint) : '';
        const retryable = status === 'failed' || status === 'conflict';
        const selectedHere = selectedRetry.filter((id) => rows.some((row) => row.id === id));
        const extra = status === 'not_found' ? (
          <Button
            type="link"
            disabled={!selectedNotFound.length || creating || task?.status === 'cancelled'}
            onClick={handleCreateMissing}
          >
            {t('ModuleLink.createMissing')}
          </Button>
        ) : retryable ? (
          <Button
            type="link"
            disabled={!selectedHere.length || creating || task?.status === 'cancelled'}
            onClick={() => handleRetryBind(selectedHere)}
          >
            {t('ModuleLink.retryBind')}
          </Button>
        ) : null;
        return (
          <Card
            key={`table-${status}`}
            size="small"
            title={t(label)}
            extra={extra}
          >
            {hintText ? (
              <p className="mt-0 text-[var(--color-text-3)]">{hintText}</p>
            ) : null}
            <Table
              rowKey="id"
              size="small"
              pagination={false}
              dataSource={rows}
              rowSelection={
                status === 'not_found'
                  ? {
                    selectedRowKeys: selectedNotFound,
                    onChange: (keys) => setSelectedNotFound(keys.map(String)),
                  }
                  : status === 'failed' || status === 'conflict'
                    ? {
                      selectedRowKeys: selectedHere,
                      onChange: (keys) => {
                        const tableIds = new Set(rows.map((row) => row.id));
                        setSelectedRetry((current) => [
                          ...current.filter((id) => !tableIds.has(id)),
                          ...keys.map(String),
                        ]);
                      },
                      getCheckboxProps: (record: MonitorCmdbTaskItem) => ({
                        disabled: !record.cmdb_id,
                      }),
                    }
                    : undefined
              }
              columns={
                status === 'conflict'
                  ? [
                    ...columns,
                    {
                      title: '',
                      key: 'bind',
                      width: 120,
                      render: (_: unknown, record: MonitorCmdbTaskItem) => (
                        <Button type="link" onClick={() => setBindItem(record)}>
                          {t('ModuleLink.bind')}
                        </Button>
                      ),
                    },
                  ]
                  : columns
              }
              locale={{ emptyText: t('ModuleLink.empty') }}
            />
          </Card>
        );
      })}
      <MonitorCmdbBindModal
        source="monitor"
        open={Boolean(bindItem)}
        modelId={bindItem?.model_id || ''}
        monitorId={bindItem?.monitor_id || ''}
        onCancel={() => setBindItem(null)}
        onSuccess={() => {
          setBindItem(null);
          void loadTask();
        }}
      />
    </div>
  );
};

export default MonitorCmdbTaskPage;
