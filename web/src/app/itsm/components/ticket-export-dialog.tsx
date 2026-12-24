'use client';

import { useEffect, useState } from 'react';
import { Alert, Button, Checkbox, Radio, Select } from 'antd';
import { FieldTip } from './field-row';
import { ItsmModal } from './interaction-surfaces';
import { useItsmApi } from '../api/useItsmApi';
import type { TicketCenterFilters, TicketExportCatalog } from '../types';
import { useTranslation } from '@/utils/i18n';

export function TicketExportDialog({ filters, selected, total, onClose, onSubmitted }: {
  filters: TicketCenterFilters;
  selected: number[];
  total: number;
  onClose: () => void;
  onSubmitted: () => void;
}) {
  const { t } = useTranslation();
  const { exportTickets, ticketExportFields } = useItsmApi();
  const [scope, setScope] = useState(selected.length ? 'selected' : 'filtered');
  const [catalog, setCatalog] = useState<TicketExportCatalog>();
  const [formCatalog, setFormCatalog] = useState<{ id: string; data?: TicketExportCatalog; error?: string }>();
  const [columns, setColumns] = useState<string[]>();
  const [workflowId, setWorkflowId] = useState(filters.workflow_id);
  const [formColumns, setFormColumns] = useState<string[]>([]);
  const [keyword, setKeyword] = useState('');
  const [searching, setSearching] = useState(false);
  const [error, setError] = useState('');
  const [refresh, setRefresh] = useState(0);
  const count = scope === 'selected' ? selected.length : total;

  useEffect(() => {
    let active = true;
    const timer = setTimeout(() => {
      setSearching(true);
      setError('');
      void ticketExportFields(filters.workflow_id ? { workflow_id: filters.workflow_id } : { q: keyword.trim() }).then(data => {
        if (!active) return;
        setCatalog(data);
        setColumns(current => current ?? data.default_columns);
        if (filters.workflow_id) setFormCatalog({ id: filters.workflow_id, data });
      }).catch(() => {
        if (active) setError(t('itsm.ticketExport.loadFieldsFailed'));
      }).finally(() => { if (active) setSearching(false); });
    }, keyword ? 250 : 0);
    return () => { active = false; clearTimeout(timer); };
  }, [ticketExportFields, keyword, filters.workflow_id, refresh, t]);

  useEffect(() => {
    if (!workflowId || filters.workflow_id) return;
    let active = true;
    void ticketExportFields({ workflow_id: workflowId }).then(data => {
      if (active) setFormCatalog({ id: workflowId, data });
    }).catch(() => {
      if (active) setFormCatalog({ id: workflowId, error: t('itsm.ticketExport.loadFormFieldsFailed') });
    });
    return () => { active = false; };
  }, [ticketExportFields, workflowId, filters.workflow_id, t]);

  const currentForm = formCatalog?.id === workflowId ? formCatalog : undefined;
  const formFields = currentForm?.data?.fields || [];
  const workflows = catalog?.workflows || [];
  const workflow = currentForm?.data?.workflow;
  const workflowOptions = workflow && !workflows.some(item => item.id === workflow.id) ? [workflow, ...workflows] : workflows;
  const updateColumns = (key: string, checked: boolean) => {
    setColumns(previous => checked ? [...(previous ?? []), key] : previous?.filter(item => item !== key));
  };
  const submitExport = async () => {
    if (!columns) return;
    await exportTickets(filters, formColumns, scope === 'selected' ? selected : undefined, {
      columns,
      ...(formColumns.length && !filters.workflow_id ? { form_workflow_id: workflowId } : {}),
    });
    onSubmitted();
  };

  return <ItsmModal open title={t('itsm.ticketExport.title')} width={760} okText={t('itsm.ticketExport.submit')} onOk={submitExport} onCancel={onClose}
    styles={{ body: { maxHeight: 'calc(100vh - 240px)', overflowY: 'auto' } }}
    okButtonProps={{ disabled: !columns || !count || count > 5000 }}>
    <div className="flex flex-col gap-4">
      <Radio.Group value={scope} onChange={event => setScope(event.target.value)}
        options={[
          { value: 'filtered', label: t('itsm.ticketExport.filteredScope', undefined, { count: total }) },
          { value: 'selected', label: t('itsm.ticketExport.selectedScope', undefined, { count: selected.length }), disabled: !selected.length },
        ]} />
      {count > 5000 && <Alert type="warning" showIcon message={t('itsm.ticketExport.maxCount')} />}
      {error && <Alert type="error" showIcon message={error} action={<Button size="small" onClick={() => setRefresh(value => value + 1)}>{t('itsm.common.retry')}</Button>} />}
      {!catalog && !error && <div role="status" aria-busy="true" aria-label={t('itsm.ticketExport.loadingFields')} className="grid grid-cols-1 gap-3 sm:grid-cols-2">
        {Array.from({ length: 2 }, (_, group) => <div key={group} aria-hidden="true" className="rounded border border-[var(--color-border)] p-3">
          <div className="mb-3 h-3 w-16 animate-neutral-pulse rounded-md bg-[var(--color-fill-1)] motion-reduce:animate-none" />
          <div className="grid grid-cols-2 gap-2">{Array.from({ length: 6 }, (_, item) => <div key={item} className="h-4 animate-neutral-pulse rounded-md bg-[var(--color-fill-1)] motion-reduce:animate-none" />)}</div>
        </div>)}
      </div>}
      {catalog && <section aria-label={t('itsm.ticketExport.ticketFields')}>
        <div className="mb-3 flex items-center justify-between">
          <h3 className="m-0 text-sm font-semibold">{t('itsm.ticketExport.ticketFields')}</h3>
          <div className="flex gap-2">
            <Button size="small" type="link" onClick={() => setColumns(catalog.groups.flatMap(group => group.columns.map(item => item.key)))}>{t('itsm.ticketExport.selectAll')}</Button>
            <Button size="small" type="link" onClick={() => setColumns(catalog.default_columns)}>{t('itsm.ticketCenter.restoreDefaults')}</Button>
          </div>
        </div>
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          {catalog.groups.map(group => <fieldset key={group.key} className="min-w-0 rounded border border-[var(--color-border)] px-3 pb-3">
            <legend className="mb-2 w-auto px-1 text-xs font-semibold">{group.label}</legend>
            <div className="grid grid-cols-2 gap-x-2 gap-y-2">
              {group.columns.map(item => <Checkbox key={item.key} checked={columns?.includes(item.key)} disabled={item.key === 'sn'}
                onChange={event => updateColumns(item.key, event.target.checked)}>{item.label}</Checkbox>)}
            </div>
          </fieldset>)}
        </div>
      </section>}
      <section aria-label={t('itsm.ticketExport.formFields')} className="flex flex-col gap-2 border-t border-[var(--color-border)] pt-3">
        <h3 className="m-0 inline-flex items-center text-sm font-semibold">{t('itsm.ticketExport.formFields')}{!filters.workflow_id && workflowId ? <FieldTip tip={t('itsm.ticketExport.otherWorkflowTip')} /> : null}</h3>
        {!filters.workflow_id && <Select aria-label={t('itsm.ticketExport.formWorkflow')} showSearch allowClear filterOption={false} value={workflowId || undefined}
          placeholder={t('itsm.ticketExport.searchWorkflow')} loading={searching}
          options={workflowOptions.map(item => ({ value: String(item.id), label: item.name }))}
          onSearch={setKeyword} onOpenChange={open => { if (!open) setKeyword(''); }}
          onChange={value => { setWorkflowId(value || ''); setFormColumns([]); setFormCatalog(undefined); }} />}
        {workflowId && <Select aria-label={t('itsm.ticketExport.formFields')} mode="multiple" allowClear showSearch maxCount={30}
          filterOption={(input, option) => `${option?.label} ${option?.value}`.toLowerCase().includes(input.toLowerCase())}
          loading={!currentForm} value={formColumns} options={formFields.map(field => ({ value: field.key, label: field.label }))}
          placeholder={t('itsm.ticketExport.selectFormFields')} notFoundContent={t('itsm.ticketExport.noFormFields')} onChange={setFormColumns} />}
        {currentForm?.error && <Alert type="warning" showIcon message={currentForm.error} />}
      </section>
    </div>
  </ItsmModal>;
}
