'use client';

import { ItsmListEntry } from '@/app/itsm/components/list-entry';
import { showItsmError } from '@/app/itsm/components/error-feedback';

import { ItsmRowActions, ItsmListToolbar, ItsmCreateButton } from '@/app/itsm/components/list-controls';

import { Button, DatePicker, Input, Radio, Select, Switch, message } from 'antd';
import dayjs from 'dayjs';
import { useCallback, useEffect, useState } from 'react';
import { ItsmDrawer as OperateModal } from '@/app/itsm/components/interaction-surfaces';
import CustomTable from '@/app/itsm/components/itsm-list-table';
import { useItsmApi } from '../../api/useItsmApi';
import { FieldRow } from '../../components/field-row';
import { useTranslation } from '@/utils/i18n';
import { ScheduleRunHistory, type ScheduleHistoryTarget } from './run-history';
import { formatTicketTime } from '../../components/ticket-collaboration';

interface ScheduleItem {
  id: number;
  name: string;
  cron: string;
  action: string;
  is_enabled: boolean;
  next_run_at: string | null;
}

interface WorkflowItem {
  id: number;
  name: string;
}

interface ActionConfig {
  task: 'create_ticket' | 'remind';
  workflow_id?: number;
  notify: boolean;
  mode: 'once' | 'cron';
  once_at?: string;
  form_data?: Record<string, unknown>;
}

const parseAction = (raw: string): ActionConfig => {
  try {
    const data = JSON.parse(raw) as ActionConfig;
    if (data.task) {
      return data;
    }
  } catch {
    // 旧数据是 create_ticket:id
  }
  const workflowId = Number(raw.split(':')[1]);
  return { task: 'create_ticket', workflow_id: Number.isFinite(workflowId) ? workflowId : undefined, notify: false, mode: 'cron' };
};

export default function Page() {
  const { t } = useTranslation();
  const api = useItsmApi();
  const [keyword, setKeyword] = useState('');
  const [items, setItems] = useState<ScheduleItem[]>([]);
  const [workflows, setWorkflows] = useState<WorkflowItem[]>([]);
  const [open, setOpen] = useState(false);
  const [editing, setEditing] = useState<ScheduleItem | null>(null);
  const [name, setName] = useState('');
  const [mode, setMode] = useState<'once' | 'cron'>('cron');
  const [cron, setCron] = useState('0 9 * * 1-5');
  const [onceAt, setOnceAt] = useState('');
  const [task, setTask] = useState<'create_ticket' | 'remind'>('create_ticket');
  const [workflowId, setWorkflowId] = useState<number>();
  const [notify, setNotify] = useState(false);
  const [formData, setFormData] = useState('{}');
  const [fieldErrors, setFieldErrors] = useState<{ workflow?: string; form?: string }>({});
  const [history, setHistory] = useState<ScheduleHistoryTarget>();
  const [permissions, setPermissions] = useState({ can_add: false, can_edit: false, can_delete: false });

  const load = useCallback(async () => {
    const scheduleData = await api.listResources('schedules') as typeof permissions & { items?: ScheduleItem[] };
    setItems(scheduleData.items || []);
    setPermissions(scheduleData);
  }, [api.listResources]);

  useEffect(() => {
    if (!api.ready) {
      return;
    }
    void load().catch((error: unknown) => showItsmError(error, t('itsm.ticket.loadFailed'), message.error));
  }, [api.ready, load]);

  const start = (item?: ScheduleItem) => {
    const config = item ? parseAction(item.action) : null;
    setEditing(item || null);
    setName(item?.name || '');
    setMode(config?.mode || 'cron');
    setCron(item?.cron || '0 9 * * 1-5');
    setOnceAt(config?.once_at || '');
    setTask(config?.task || 'create_ticket');
    setWorkflowId(config?.workflow_id);
    setNotify(Boolean(config?.notify));
    setFormData(JSON.stringify(config?.form_data || {}, null, 2));
    setFieldErrors({});
    setOpen(true);
  };

  useEffect(() => {
    if (!open || task !== 'create_ticket') return;
    let active = true;
    void api.listTicketWorkflows().then((response) => {
      if (active) setWorkflows((response as { items: WorkflowItem[] }).items);
    }).catch((error: unknown) => {
      if (active) showItsmError(error, t('itsm.ticket.loadFailed'), message.error);
    });
    return () => { active = false; };
  }, [open, task, api.listTicketWorkflows]);

  const save = async () => {
    const errors: { workflow?: string; form?: string } = {};
    let values = {};
    if (task === 'create_ticket') {
      if (!workflowId) errors.workflow = t('itsm.rule.needWorkflow');
      try {
        values = JSON.parse(formData);
        if (!values || Array.isArray(values) || typeof values !== 'object') errors.form = t('itsm.rule.schedulePage.formParametersMustBeObject');
      } catch {
        errors.form = t('itsm.rule.schedulePage.formParametersMustBeObject');
      }
    }
    setFieldErrors(errors);
    if (errors.workflow || errors.form) return;
    const body = {
      name,
      cron: mode === 'cron' ? cron : '',
      action: JSON.stringify({ task, workflow_id: workflowId, notify, mode, once_at: onceAt, form_data: values }),
    };
    if (editing) {
      await api.updateResource('schedules', editing.id, body);
    } else {
      await api.createResource('schedules', body);
    }
    setOpen(false);
    message.success(editing ? t('itsm.portal.saved') : t('itsm.portal.created'));
    await load();
  };

  return (
    <div className="flex h-full min-h-0 flex-col overflow-hidden rounded-md bg-[var(--color-bg)] p-4">
      <div className="flex min-h-0 flex-1 flex-col">
        <ItsmListToolbar search={{ value: keyword, onChange: setKeyword, label: t('itsm.rule.schedulePage.search'), placeholder: t('itsm.rule.schedulePage.searchPlaceholder') }} actions={<>
          <Button onClick={() => setHistory({})}>{t('itsm.rule.schedulePage.runHistory')}</Button>
          {permissions.can_add && <ItsmCreateButton onClick={() => start()} />}
        </>} />
        <CustomTable fill queryKey={keyword}
          rowKey="id"
          dataSource={items.filter(item => `${item.name}`.toLowerCase().includes(keyword.trim().toLowerCase()))}
          locale={{ emptyText: t('itsm.rule.emptySchedule') }}
          columns={[
            { title: t('itsm.portal.name'), dataIndex: 'name', key: 'name', fixed: 'left', width: 200, render: (value: string, item: ScheduleItem) => <ItsmListEntry allowed={permissions.can_edit} onClick={() => start(item)}>{value}</ItsmListEntry> },
            { title: t('itsm.rule.mode'), key: 'mode', render: (_value: unknown, item: ScheduleItem) => parseAction(item.action).mode === 'once' ? t('itsm.rule.once') : t('itsm.rule.cron') },
            { title: t('itsm.rule.period'), dataIndex: 'cron', key: 'cron', render: (value: string) => value || '—' },
            { title: t('itsm.rule.taskType'), key: 'task', render: (_value: unknown, item: ScheduleItem) => parseAction(item.action).task === 'remind' ? t('itsm.rule.remind') : t('itsm.rule.createTicket') },
            { title: t('itsm.rule.notifyCol'), key: 'notify', render: (_value: unknown, item: ScheduleItem) => parseAction(item.action).notify ? t('itsm.rule.send') : t('itsm.rule.noSend') },
            { title: t('itsm.rule.schedulePage.nextRun'), dataIndex: 'next_run_at', render: (value: string | null) => value ? formatTicketTime(value) : '—' },
            {
              title: t('itsm.admin.enable'),
              dataIndex: 'is_enabled',
              key: 'is_enabled',
              render: (value: boolean, item: ScheduleItem) => (
                <Switch aria-label={t('itsm.rule.schedulePage.enableTask', undefined, { name: item.name })} checked={value} disabled={!permissions.can_edit} onChange={(checked) => {
                  void api.updateResource('schedules', item.id, { is_enabled: checked }).then(load).catch((error: unknown) => showItsmError(error, t('itsm.common.saveFailed'), message.error));
                }} />
              ),
            },
            { fixed: 'right' as const, width: 240,
              title: t('itsm.ticket.action'),
              key: 'actions',
              render: (_value: unknown, item: ScheduleItem) => <ItsmRowActions items={[
                { key: 'edit', label: t('itsm.common.edit'), kind: 'edit', hidden: !permissions.can_edit, onClick: () => start(item) },
                { key: 'history', label: t('itsm.rule.schedulePage.viewRunHistory'), kind: 'history', onClick: () => setHistory({ id: item.id, name: item.name }) },
                { key: 'delete', label: t('itsm.common.delete'), kind: 'delete', hidden: !permissions.can_delete, danger: true, confirm: { title: t('itsm.rule.deleteSchedule') }, onClick: () => api.deleteResource('schedules', item.id).then(load) },
              ]} />,
            },
          ]}
        />
      </div>
      {history && <ScheduleRunHistory target={history} onClose={() => { setHistory(undefined); void load().catch(() => undefined); }} />}
      <OperateModal formValue={{name,mode,cron,onceAt,task,workflowId,notify,formData}} title={editing ? t('itsm.rule.editSchedule') : t('itsm.rule.newSchedule')} open={open} onCancel={() => setOpen(false)} onOk={save}>
        <div className="flex flex-col gap-6 text-sm">
          <FieldRow label={t('itsm.portal.name')}>
            <Input aria-label={t('itsm.rule.schedulePage.taskName')} maxLength={128} value={name} onChange={(event) => setName(event.target.value)} />
          </FieldRow>
          <FieldRow label={t('itsm.rule.mode')}>
            <Radio.Group value={mode} onChange={(event) => setMode(event.target.value)}>
              <Radio value="once">{t('itsm.rule.once')}</Radio>
              <Radio value="cron">{t('itsm.rule.cron')}</Radio>
            </Radio.Group>
          </FieldRow>
          {mode === 'once' ? (
            <FieldRow label={t('itsm.rule.once')}>
              <DatePicker aria-label={t('itsm.rule.schedulePage.runAt')} showTime className="w-full" value={onceAt ? dayjs(onceAt) : null} onChange={(value) => setOnceAt(value ? value.toISOString() : '')} />
            </FieldRow>
          ) : (
            <FieldRow label={t('itsm.rule.period')}>
              <Input aria-label={t('itsm.rule.schedulePage.cronExpression')} placeholder={t('itsm.rule.cronHint')} value={cron} onChange={(event) => setCron(event.target.value)} />
            </FieldRow>
          )}
          <FieldRow label={t('itsm.rule.taskType')}>
            <Select className="w-full" value={task} options={[{ value: 'create_ticket', label: t('itsm.rule.createTicket') }, { value: 'remind', label: t('itsm.rule.remind') }]} onChange={setTask} />
          </FieldRow>
          {task === 'create_ticket' && <>
            <FieldRow label={t('itsm.ticket.flow')} required error={fieldErrors.workflow}>
              <Select aria-label={t('itsm.rule.schedulePage.targetWorkflow')} status={fieldErrors.workflow ? 'error' : undefined} showSearch optionFilterProp="label" className="w-full" placeholder={t('itsm.rule.pickWorkflow')} value={workflowId} options={workflows.map((item) => ({ value: item.id, label: item.name }))} onChange={value => { setFieldErrors(current => ({ ...current, workflow: undefined })); setWorkflowId(value); }} />
            </FieldRow>
            <FieldRow label={t('itsm.rule.schedulePage.formParameters')} required error={fieldErrors.form} tip={t('itsm.rule.schedulePage.formParametersHint')}>
              <Input.TextArea aria-label={t('itsm.rule.schedulePage.formParameters')} status={fieldErrors.form ? 'error' : undefined} rows={4} value={formData} onChange={event => { setFieldErrors(current => ({ ...current, form: undefined })); setFormData(event.target.value); }} />
            </FieldRow>
            <FieldRow label={t('itsm.rule.notifyCol')}>
              <Switch checked={notify} onChange={setNotify} />
            </FieldRow>
          </>}
        </div>
      </OperateModal>
    </div>
  );
}
