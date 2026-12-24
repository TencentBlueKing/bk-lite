'use client';

import { useEffect, useState } from 'react';
import { Alert, Button, DatePicker, Input, InputNumber, Select, Tooltip } from 'antd';
import { DeleteOutlined, PlusOutlined, QuestionCircleOutlined } from '@ant-design/icons';
import dayjs from 'dayjs';
import { useItsmApi } from '../api/useItsmApi';
import type { TicketCenterFilters, TicketFilterField, TicketFilterWorkflow, TicketFormCondition, TicketFormOperator } from '../types';
import { useTranslation } from '@/utils/i18n';

const OPERATORS: Record<TicketFilterField['type'], TicketFormOperator[]> = {
  input: ['contains', 'eq'], textarea: ['contains', 'eq'], number: ['eq', 'gte', 'lte'], date: ['eq'], radio: ['eq'], select: ['eq'],
};
const OPERATOR_LABEL_KEYS: Record<TicketFormOperator, string> = {
  contains: 'itsm.ticketCenter.operatorContains', eq: 'itsm.ticketCenter.operatorEqual',
  gte: 'itsm.ticketCenter.operatorGreaterOrEqual', lte: 'itsm.ticketCenter.operatorLessOrEqual',
};

export const completeFormConditions = (conditions: TicketFormCondition[]) =>
  conditions.every(({ key, value }) => key && (typeof value === 'number' ? Number.isFinite(value) : value?.trim()));

export function useTicketFormFields(workflowId: string, enabled: boolean) {
  const { t } = useTranslation();
  const { ticketFilterFields } = useItsmApi();
  const [result, setResult] = useState<{ id: string; fields: TicketFilterField[]; workflow?: TicketFilterWorkflow; error?: string }>();
  useEffect(() => {
    if (!enabled || !workflowId) return;
    let active = true;
    void ticketFilterFields(workflowId).then(value => {
      if (active) setResult({ id: workflowId, ...(value as { workflow: TicketFilterWorkflow; fields: TicketFilterField[] }) });
    }).catch(() => {
      if (active) setResult({ id: workflowId, fields: [], error: t('itsm.ticketCenter.formFieldsLoadFailed') });
    });
    return () => { active = false; };
  }, [enabled, workflowId, ticketFilterFields, t]);
  return {
    fields: result?.id === workflowId ? result.fields : [],
    workflow: result?.id === workflowId ? result.workflow : undefined,
    error: result?.id === workflowId ? result.error : undefined,
    loading: Boolean(workflowId && result?.id !== workflowId),
  };
}

export function TicketFormFilters({ filters, active, onChange }: {
  filters: TicketCenterFilters;
  active: boolean;
  onChange: (next: TicketCenterFilters) => void;
}) {
  const { t } = useTranslation();
  const { ticketFilterWorkflows } = useItsmApi();
  const { workflow, fields, loading, error } = useTicketFormFields(filters.workflow_id, active);
  const [open, setOpen] = useState(false);
  const [keyword, setKeyword] = useState('');
  const [workflows, setWorkflows] = useState<TicketFilterWorkflow[]>([]);
  const [searching, setSearching] = useState(false);
  const [workflowsError, setWorkflowsError] = useState('');
  useEffect(() => {
    if (!active || !open) return;
    let live = true;
    const timer = setTimeout(() => {
      setSearching(true);
      setWorkflowsError('');
      void ticketFilterWorkflows(keyword.trim()).then(result => {
        if (live) setWorkflows((result as { workflows: TicketFilterWorkflow[] }).workflows);
      }).catch(() => {
        if (live) { setWorkflows([]); setWorkflowsError(t('itsm.ticketCenter.workflowsLoadFailed')); }
      }).finally(() => { if (live) setSearching(false); });
    }, keyword ? 250 : 0);
    return () => { live = false; clearTimeout(timer); };
  }, [active, open, keyword, ticketFilterWorkflows, t]);

  const conditions = filters.form_filters;
  const update = (index: number, change: Partial<TicketFormCondition>) =>
    onChange({ ...filters, form_filters: conditions.map((row, position) => position === index ? { ...row, ...change } : row) });
  const workflowOptions = workflow && !workflows.some(item => item.id === workflow.id) ? [workflow, ...workflows] : workflows;

  return <div className="col-span-2 flex min-w-0 flex-col gap-2 border-t border-[var(--color-border)] pt-3">
    <label className="flex flex-col gap-1">
      <span className="inline-flex items-center gap-1">{t('itsm.ticketCenter.workflow')}
        <Tooltip title={t('itsm.ticketCenter.workflowFilterHelp')}>
          <button type="button" aria-label={t('itsm.ticketCenter.workflowFilterHelp')} className="inline-flex cursor-help border-0 bg-transparent p-0 text-[var(--color-text-3)]" onClick={event => event.preventDefault()}><QuestionCircleOutlined /></button>
        </Tooltip>
      </span>
      <Select aria-label={t('itsm.ticketCenter.filterWorkflow')} showSearch allowClear filterOption={false} placeholder={t('itsm.ticketCenter.searchVisibleWorkflow')}
        options={workflowOptions.map(item => ({ label: item.name, value: String(item.id) }))}
        loading={searching} notFoundContent={workflowsError || t('itsm.ticketCenter.noMatchingWorkflow')}
        value={filters.workflow_id || undefined} onSearch={setKeyword}
        onOpenChange={value => { setOpen(value); if (!value) { setKeyword(''); setSearching(false); } }}
        onChange={value => onChange({ ...filters, workflow_id: value || '', form_filters: [] })} />
    </label>
    {error && <Alert showIcon type="warning" message={error} />}
    {filters.workflow_id && !loading && !error && !fields.length && <span className="text-xs text-[var(--color-text-3)]">{t('itsm.ticketCenter.noFilterableFields')}</span>}
    {filters.workflow_id && (loading || fields.length > 0) && <div className="flex min-h-8 items-center justify-between gap-3">
      <span className="text-sm leading-5 text-[var(--color-text-2)]">{t('itsm.ticketCenter.formConditions')}</span>
      <Button type="text" size="small" className="shrink-0 px-1" icon={<PlusOutlined />} aria-label={t('itsm.ticketCenter.addFormCondition')} disabled={loading || conditions.length >= 8}
        onClick={() => onChange({ ...filters, form_filters: [...conditions, { key: '', operator: 'eq', value: null }] })}>{t('itsm.ticketCenter.addFormCondition')}</Button>
    </div>}
    {conditions.map((condition, index) => {
      const field = fields.find(item => item.key === condition.key);
      const operators = field ? OPERATORS[field.type] : [];
      const valueLabel = t('itsm.ticketCenter.conditionValue', undefined, { index: index + 1 });
      return <div key={index} className="grid min-w-0 grid-cols-[minmax(0,1fr)_112px] items-start gap-2 sm:grid-cols-[minmax(0,1fr)_112px_minmax(0,1fr)_auto]">
        <Select aria-label={t('itsm.ticketCenter.formFieldIndex', undefined, { index: index + 1 })} placeholder={t('itsm.ticketCenter.field')} showSearch optionFilterProp="label" loading={loading}
          value={condition.key || undefined}
          options={fields.map(item => ({ label: item.label, value: item.key }))}
          onChange={key => {
            const selected = fields.find(item => item.key === key);
            if (selected) update(index, { key, operator: OPERATORS[selected.type][0], value: null });
          }} />
        <Select aria-label={t('itsm.ticketCenter.matchingMethodIndex', undefined, { index: index + 1 })} placeholder={t('itsm.ticketCenter.matchingMethod')} disabled={!field} value={field ? condition.operator : undefined}
          options={operators.map(value => ({ label: t(OPERATOR_LABEL_KEYS[value]), value }))}
          onChange={operator => update(index, { operator })} />
        {field?.type === 'number' ? <InputNumber aria-label={valueLabel} className="!w-full" value={typeof condition.value === 'number' ? condition.value : null} onChange={value => update(index, { value })} />
        : field?.type === 'date' ? <DatePicker aria-label={valueLabel} className="w-full" value={condition.value ? dayjs(String(condition.value)) : null} onChange={value => update(index, { value: value?.format('YYYY-MM-DD') ?? null })} />
        : field?.options.length ? <Select aria-label={valueLabel} showSearch optionFilterProp="label" placeholder={t('itsm.ticketCenter.selectValue')}
            options={field.options} value={condition.value ?? undefined} onChange={value => update(index, { value })} />
        : <Input aria-label={valueLabel} placeholder={field?.type === 'radio' || field?.type === 'select' ? t('itsm.ticketCenter.optionValue') : t('itsm.ticketCenter.conditionValueLabel')}
            disabled={!field} maxLength={200} value={condition.value ?? ''} onChange={event => update(index, { value: event.target.value })} />}
        <Tooltip title={t('itsm.ticketCenter.removeCondition')}><Button className="justify-self-end" type="text" aria-label={t('itsm.ticketCenter.removeFormConditionIndex', undefined, { index: index + 1 })} icon={<DeleteOutlined />}
          onClick={() => onChange({ ...filters, form_filters: conditions.filter((_, position) => position !== index) })} /></Tooltip>
      </div>;
    })}
  </div>;
}
