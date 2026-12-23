'use client';

import { Input, InputNumber, Select, Switch, Tag, message } from 'antd';
import { useCallback, useEffect, useState } from 'react';
import { ItsmDrawer } from '@/app/itsm/components/interaction-surfaces';
import { ItsmCreateButton, ItsmListToolbar, ItsmRowActions } from '@/app/itsm/components/list-controls';
import { ItsmListEntry } from '@/app/itsm/components/list-entry';
import CustomTable from '@/app/itsm/components/itsm-list-table';
import { useItsmApi } from '../../api/useItsmApi';
import { FieldRow } from '../../components/field-row';
import { UserSelector } from '../../components/user-selector';
import { showItsmError } from '../../components/error-feedback';
import { useTranslation } from '@/utils/i18n';

interface PolicyDraft {
  name: string;
  workflow_id?: number;
  calendar_id?: number;
  target: string;
  minutes: number;
  warning_minutes: number;
  escalation_users: string[];
  category: string;
  is_enabled: boolean;
}

interface PolicyItem extends PolicyDraft {
  id: number;
  workflow_name: string;
}

interface NamedItem { id: number; name: string }

const CATEGORIES = ['SLA', 'SLO', 'OLA', 'UC'].map(label => ({ value: label.toLowerCase(), label }));
const EMPTY_DRAFT: PolicyDraft = {
  name: '', category: 'sla', target: 'response', minutes: 60, warning_minutes: 0, escalation_users: [], is_enabled: true,
};

export default function SlaRulePage() {
  const { t } = useTranslation();
  const { ready, listSla, listWorkflows, saveSla } = useItsmApi();
  const [keyword, setKeyword] = useState('');
  const [policies, setPolicies] = useState<PolicyItem[]>([]);
  const [calendars, setCalendars] = useState<NamedItem[]>([]);
  const [workflows, setWorkflows] = useState<NamedItem[]>([]);
  const [canEdit, setCanEdit] = useState(false);
  const [draft, setDraft] = useState<PolicyDraft>();
  const [fieldErrors, setFieldErrors] = useState<Record<string, string>>({});
  const [editingId, setEditingId] = useState<number>();
  const targets = [{ value: 'response', label: t('itsm.rule.slaPage.responseTarget') }, { value: 'resolve', label: t('itsm.rule.slaPage.resolveTarget') }];
  const load = useCallback(async () => {
    const result = await listSla() as { policies: PolicyItem[]; calendars: NamedItem[]; can_edit: boolean };
    setPolicies(result.policies);
    setCalendars(result.calendars);
    setCanEdit(result.can_edit);
  }, [listSla]);

  useEffect(() => {
    if (ready) void load().catch((error: unknown) => showItsmError(error, t('itsm.common.operationFailed'), message.error));
  }, [ready, load, t]);

  const open = Boolean(draft);
  useEffect(() => {
    if (!open) return;
    let active = true;
    void listWorkflows().then(result => {
      if (active) setWorkflows((result as { items: NamedItem[] }).items);
    }).catch((error: unknown) => { if (active) showItsmError(error, t('itsm.rule.slaPage.workflowLoadFailed'), message.error); });
    return () => { active = false; };
  }, [open, listWorkflows, t]);

  const edit = (item?: PolicyItem) => {
    setEditingId(item?.id);
    setFieldErrors({});
    setDraft(item || EMPTY_DRAFT);
  };
  const change = (values: Partial<PolicyDraft>) => {
    setFieldErrors({});
    setDraft(current => current ? { ...current, ...values } : current);
  };

  const save = async () => {
    if (!draft) return;
    const errors: Record<string, string> = {
      ...(draft.name.trim() ? {} : { name: t('itsm.rule.slaPage.nameRequired') }),
      ...(draft.workflow_id ? {} : { workflow: t('itsm.rule.slaPage.workflowRequired') }),
      ...(draft.calendar_id ? {} : { calendar: t('itsm.rule.slaPage.calendarRequired') }),
      ...(draft.warning_minutes >= draft.minutes ? { warning: t('itsm.rule.slaPage.warningMustBeShorter') } : {}),
    };
    setFieldErrors(errors);
    if (Object.keys(errors).length) return;
    await saveSla({ ...draft, kind: 'policy', policy_id: editingId, name: draft.name.trim() });
    setDraft(undefined);
    await load();
  };

  return <div className="flex h-full min-h-0 flex-col overflow-hidden rounded-md bg-[var(--color-bg)] p-4">
    <ItsmListToolbar search={{ value: keyword, onChange: setKeyword, placeholder: t('itsm.rule.slaPage.searchPolicyOrWorkflow') }}
      actions={canEdit ? <ItsmCreateButton onClick={() => edit()} /> : null} />
    <CustomTable fill queryKey={keyword} rowKey="id"
      dataSource={policies.filter(item => `${item.name} ${item.workflow_name} ${item.category}`.toLowerCase().includes(keyword.trim().toLowerCase()))}
      locale={{ emptyText: t('itsm.rule.slaPage.emptyPolicies') }}
      columns={[
        { title: t('itsm.rule.slaPage.name'), dataIndex: 'name', key: 'name', fixed: 'left', width: 200, render: (name: string, item: PolicyItem) => <ItsmListEntry allowed={canEdit} onClick={() => edit(item)}>{name}</ItsmListEntry> },
        { title: t('itsm.rule.slaPage.workflow'), dataIndex: 'workflow_name', key: 'workflow', render: (value: string) => value || t('itsm.rule.slaPage.unbound') },
        { title: t('itsm.rule.slaPage.category'), dataIndex: 'category', key: 'category', render: (value: string) => value.toUpperCase() },
        { title: t('itsm.rule.slaPage.target'), dataIndex: 'target', key: 'target', render: (value: string) => targets.find(item => item.value === value)?.label },
        { title: t('itsm.rule.slaPage.timeLimit'), dataIndex: 'minutes', key: 'minutes', render: (value: number) => t('itsm.rule.slaPage.minutes', undefined, { count: value }) },
        { title: t('itsm.rule.slaPage.warning'), dataIndex: 'warning_minutes', key: 'warning', render: (value: number) => value ? t('itsm.rule.slaPage.warningEarly', undefined, { count: value }) : '—' },
        { title: t('itsm.rule.slaPage.escalation'), dataIndex: 'escalation_users', key: 'escalation', render: (value: string[]) => value.length ? t('itsm.rule.slaPage.peopleCount', undefined, { count: value.length }) : '—' },
        { title: t('itsm.rule.slaPage.status'), dataIndex: 'is_enabled', key: 'enabled', render: (value: boolean, item: PolicyItem) => canEdit && item.workflow_id
          ? <Switch aria-label={t('itsm.rule.slaPage.enablePolicyFor', undefined, { name: item.name })} checked={value} onChange={checked => {
            void saveSla({ policy_id: item.id, is_enabled: checked }).then(load).catch((error: unknown) => showItsmError(error, t('itsm.common.saveFailed'), message.error));
          }} />
          : <Tag bordered={false} color={item.workflow_id && value ? 'success' : 'default'}>{item.workflow_id && value ? t('itsm.admin.enabled') : t('itsm.rule.slaPage.disabled')}</Tag> },
        ...(canEdit ? [{ title: t('itsm.common.action'), key: 'actions', width: 120, render: (_value: unknown, item: PolicyItem) => <ItsmRowActions items={[
          { key: 'edit', kind: 'edit', label: t('itsm.rule.slaPage.editPolicy'), onClick: () => edit(item) },
        ]} /> }] : []),
      ]} />
    {draft && <ItsmDrawer open title={editingId ? t('itsm.rule.slaPage.editTitle') : t('itsm.rule.slaPage.newTitle')} formValue={draft}
      onCancel={() => setDraft(undefined)} onOk={save}>
      <div className="flex flex-col gap-6">
        <FieldRow label={t('itsm.rule.slaPage.policyName')} required error={fieldErrors.name}><Input aria-label={t('itsm.rule.slaPage.policyName')} status={fieldErrors.name ? 'error' : undefined} maxLength={128} value={draft.name} onChange={e => change({ name: e.target.value })} /></FieldRow>
        <FieldRow label={t('itsm.rule.slaPage.appliesToWorkflow')} required error={fieldErrors.workflow} tip={t('itsm.rule.slaPage.workflowHint')}><Select aria-label={t('itsm.rule.slaPage.appliesToWorkflow')} status={fieldErrors.workflow ? 'error' : undefined} className="w-full" showSearch optionFilterProp="label" value={draft.workflow_id} options={workflows.map(item => ({ value: item.id, label: item.name }))} onChange={workflow_id => change({ workflow_id })} /></FieldRow>
        <FieldRow label={t('itsm.rule.slaPage.policyCategory')}><Select aria-label={t('itsm.rule.slaPage.policyCategory')} className="w-full" value={draft.category} options={CATEGORIES} onChange={category => change({ category })} /></FieldRow>
        <FieldRow label={t('itsm.rule.slaPage.target')}><Select aria-label={t('itsm.rule.slaPage.target')} className="w-full" value={draft.target} options={targets} onChange={target => change({ target })} /></FieldRow>
        <FieldRow label={t('itsm.rule.slaPage.serviceWindow')} required error={fieldErrors.calendar}><Select aria-label={t('itsm.rule.slaPage.serviceWindow')} status={fieldErrors.calendar ? 'error' : undefined} className="w-full" showSearch optionFilterProp="label" value={draft.calendar_id} options={calendars.map(item => ({ value: item.id, label: item.name }))} onChange={calendar_id => change({ calendar_id })} /></FieldRow>
        <FieldRow label={t('itsm.rule.slaPage.timeLimitMinutes')}><InputNumber aria-label={t('itsm.rule.slaPage.timeLimitMinutes')} className="w-full" min={1} max={525600} precision={0} value={draft.minutes} onChange={value => change({ minutes: value ?? 1 })} /></FieldRow>
        <FieldRow label={t('itsm.rule.slaPage.warningLeadMinutes')} error={fieldErrors.warning} tip={t('itsm.rule.slaPage.warningHint')}>
          <InputNumber aria-label={t('itsm.rule.slaPage.warningLeadMinutes')} status={fieldErrors.warning ? 'error' : undefined} className="w-full" min={0} precision={0} value={draft.warning_minutes} onChange={value => change({ warning_minutes: value ?? 0 })} />
        </FieldRow>
        <FieldRow label={t('itsm.rule.slaPage.escalationRecipients')} tip={t('itsm.rule.slaPage.escalationHint')}>
          <UserSelector ariaLabel={t('itsm.rule.slaPage.escalationRecipients')} allowClear value={draft.escalation_users} onChange={escalation_users => change({ escalation_users })} />
        </FieldRow>
        <FieldRow label={t('itsm.rule.slaPage.enablePolicy')}><Switch aria-label={t('itsm.rule.slaPage.enablePolicy')} checked={draft.is_enabled} onChange={is_enabled => change({ is_enabled })} /></FieldRow>
      </div>
    </ItsmDrawer>}
  </div>;
}
