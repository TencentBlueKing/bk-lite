'use client';

import React, { useEffect, useMemo, useState } from 'react';
import { Button, Card, Checkbox, Modal, Select, Space, Table, message } from 'antd';
import type { ColumnsType } from 'antd/es/table';
import { useParams } from 'next/navigation';
import { applySameOriginNavigation } from '@/console-layout';
import { useTranslation } from '@/utils/i18n';
import useApiClient from '@/utils/request';
import { useMonitorObjects } from '@/app/module-link/useMonitorObjects';
import { groupLinkTaskItems, useLinkTask } from '@/app/module-link/useLinkTask';
import MonitorCmdbBindModal from '@/app/module-link/MonitorCmdbBindModal';
import {
  useModuleLinkApi,
  type CmdbMonitorTask,
  type CmdbMonitorTaskItem,
} from '@/app/module-link/api';

const STATUS_SECTIONS = [
  { status: 'needs_object', label: 'ModuleLink.statusNeedsObject' },
  { status: 'not_found', label: 'ModuleLink.statusNotFound', hint: 'ModuleLink.configureHint' },
  { status: 'conflict', label: 'ModuleLink.statusConflict' },
  { status: 'ok', label: 'ModuleLink.statusOk', hint: 'ModuleLink.statusOkHint' },
  { status: 'already_linked', label: 'ModuleLink.statusAlreadyLinked', hint: 'ModuleLink.statusAlreadyLinkedHint' },
  { status: 'failed', label: 'ModuleLink.statusFailed' },
  { status: 'skipped_model', label: 'ModuleLink.statusSkipped' },
] as const;

const CmdbMonitorTaskPage = () => {
  const { t } = useTranslation();
  const params = useParams();
  const taskId = String(params?.id || '');
  const { getCmdbMonitorTask, cancelCmdbMonitorTask, assignCmdbMonitorObject } =
    useModuleLinkApi();
  const { get } = useApiClient();
  const getMonitorObject = useMonitorObjects(get);
  const { task, setTask, loading, loadTask, handleCancel } = useLinkTask<CmdbMonitorTask>(
    taskId, getCmdbMonitorTask, cancelCmdbMonitorTask,
  );
  const [objects, setObjects] = useState<Array<{ id: number; name: string }>>([]);
  const [assignOpen, setAssignOpen] = useState(false);
  const [assignItems, setAssignItems] = useState<CmdbMonitorTaskItem[]>([]);
  const [objectName, setObjectName] = useState<string>();
  const [remember, setRemember] = useState(false);
  const [assigning, setAssigning] = useState(false);
  const [bindItem, setBindItem] = useState<CmdbMonitorTaskItem | null>(null);

  useEffect(() => {
    void getMonitorObject()
      .then((rows: Array<{ id: number; name: string }>) => {
        setObjects(Array.isArray(rows) ? rows : []);
      })
      .catch(() => setObjects([]));
  }, [getMonitorObject]);

  const drafts = task?.drafts || [];
  const sections = groupLinkTaskItems(STATUS_SECTIONS, task?.items || [], task?.summary || {});

  const columns: ColumnsType<CmdbMonitorTaskItem> = useMemo(
    () => [
      { title: t('ModuleLink.instName'), dataIndex: 'inst_name', ellipsis: true },
      { title: t('ModuleLink.model'), dataIndex: 'model_id', width: 140 },
      { title: t('ModuleLink.ip'), dataIndex: 'ip', width: 140 },
      { title: t('ModuleLink.monitorId'), dataIndex: 'monitor_id', ellipsis: true },
      { title: t('ModuleLink.rowMessage'), dataIndex: 'message', ellipsis: true },
    ],
    [t],
  );

  const openAssign = (rows: CmdbMonitorTaskItem[]) => {
    setAssignItems(rows);
    setObjectName(undefined);
    setRemember(false);
    setAssignOpen(true);
  };

  const handleAssign = async () => {
    if (!taskId || !objectName) {
      message.warning(t('ModuleLink.objectNameRequired'));
      return;
    }
    setAssigning(true);
    try {
      const data = await assignCmdbMonitorObject(taskId, {
        item_ids: assignItems.map((item) => item.id),
        object_name: objectName,
        remember,
      });
      setTask(data);
      setAssignOpen(false);
      message.success(t('ModuleLink.assignSuccess'));
    } catch {
      message.error(t('ModuleLink.loadFailed'));
    } finally {
      setAssigning(false);
    }
  };

  const goConfigure = (objectNameForDraft: string) => {
    const draft = drafts.find((item) => item.object_name === objectNameForDraft);
    const object = objects.find((item) => item.name === objectNameForDraft);
    if (!draft || !object) {
      message.error(t('ModuleLink.missingObject'));
      return;
    }
    applySameOriginNavigation(
      `/monitor/integration/list?objId=${encodeURIComponent(String(object.id))}&cmdb_draft=${encodeURIComponent(draft.id)}`,
      { explicitNewWindow: true },
    );
  };

  return (
    <div className="flex h-full min-h-0 flex-col gap-4 overflow-auto bg-[var(--color-bg-1)] p-5">
      <div className="flex items-start justify-between gap-4">
        <div>
          <h1 className="m-0 text-lg font-semibold text-[var(--color-text-1)]">
            {t('ModuleLink.taskTitle')}
          </h1>
          <p className="mt-1 mb-0 text-[var(--color-text-2)]">{t('ModuleLink.taskSubtitle')}</p>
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
        const extra =
          status === 'not_found' ? (
            <Space wrap>
              {[...new Set(rows.map((item) => item.object_name).filter(Boolean))].map((name) => (
                <Button type="link" key={name} onClick={() => goConfigure(name)}>
                  {name} · {t('ModuleLink.goConfigure')}
                </Button>
              ))}
            </Space>
          ) : status === 'needs_object' ? (
            <Button type="link" disabled={!rows.length} onClick={() => openAssign(rows)}>
              {t('ModuleLink.assignObject')}
            </Button>
          ) : null;
        return (
          <Card
            key={`table-${status}`}
            size="small"
            title={t(label)}
            extra={extra}
          >
            {status === 'not_found' || hintText ? (
              <p className="mt-0 text-[var(--color-text-3)]">{hintText}</p>
            ) : null}
            <Table
              rowKey="id"
              size="small"
              pagination={false}
              dataSource={rows}
              columns={
                status === 'conflict'
                  ? [
                    ...columns,
                    {
                      title: '',
                      key: 'bind',
                      width: 120,
                      render: (_: unknown, record: CmdbMonitorTaskItem) => (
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
      <Modal
        open={assignOpen}
        title={t('ModuleLink.assignObject')}
        onCancel={() => setAssignOpen(false)}
        onOk={() => void handleAssign()}
        confirmLoading={assigning}
        destroyOnClose
      >
        <p className="text-[var(--color-text-2)]">{t('ModuleLink.assignObjectHelp')}</p>
        <Select
          className="w-full"
          showSearch
          optionFilterProp="label"
          placeholder={t('ModuleLink.objectName')}
          value={objectName}
          onChange={setObjectName}
          options={objects.map((item) => ({ value: item.name, label: item.name }))}
        />
        <Checkbox
          className="mt-3"
          checked={remember}
          onChange={(event) => setRemember(event.target.checked)}
        >
          {t('ModuleLink.rememberMapping')}
        </Checkbox>
      </Modal>
      <MonitorCmdbBindModal
        source="cmdb"
        open={Boolean(bindItem)}
        instUuid={bindItem?.inst_uuid || ''}
        alreadyLinked={false}
        onCancel={() => setBindItem(null)}
        onSuccess={() => {
          setBindItem(null);
          void loadTask();
        }}
      />
    </div>
  );
};

export default CmdbMonitorTaskPage;
