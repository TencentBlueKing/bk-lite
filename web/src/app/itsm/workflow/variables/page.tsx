'use client';

import ItsmListTable from '../../components/itsm-list-table';
import { showItsmError } from '@/app/itsm/components/error-feedback';
import { ItsmListToolbar } from '../../components/list-controls';
import { Button, Input, Select, message } from 'antd';
import { useCallback, useEffect, useState } from 'react';
import { useItsmApi } from '../../api/useItsmApi';
import type { WorkflowListItem } from '../../types';
import { useTranslation } from '@/utils/i18n';

interface VariableItem {
  id: number;
  key: string;
  name: string;
}

export default function WorkflowVariablesPage() {
  const { t } = useTranslation();
  const api = useItsmApi();
  const [keyword,setKeyword] = useState('');
  const [workflows, setWorkflows] = useState<WorkflowListItem[]>([]);
  const [workflowId, setWorkflowId] = useState<number | undefined>();
  const [variables, setVariables] = useState<VariableItem[]>([]);
  const [keyName, setKeyName] = useState('');
  const [sample, setSample] = useState('');
  const [result, setResult] = useState('');

  const load = useCallback(async (id?: number) => {
    const data = await api.listWorkflows() as { items?: WorkflowListItem[] };
    const items = data.items || [];
    setWorkflows(items);
    const nextId = id || items[0]?.id;
    setWorkflowId(nextId);
    if (!nextId) {
      setVariables([]);
      return;
    }
    const variableData = await api.listVariables(nextId) as { items?: VariableItem[] };
    setVariables(variableData.items || []);
  }, [api.listVariables, api.listWorkflows]);

  useEffect(() => {
    if (!api.ready) {
      return;
    }
    void load().catch((error: unknown) => showItsmError(error, t('itsm.workflow.variablesPage.loadFailed'), message.error));
  }, [api.ready, load, t]);

  return (
    <div className="flex h-full min-h-0 flex-col gap-3 overflow-hidden rounded-md bg-[var(--color-bg)] p-4">
      <ItsmListToolbar search={{value:keyword,onChange:setKeyword,label:t('itsm.workflow.variablesPage.search'),placeholder:t('itsm.admin.searchName')}} leading={<Select aria-label={t('itsm.workflow.variablesPage.workflow')} className="w-60 max-w-full" showSearch optionFilterProp="label" value={workflowId} options={workflows.map(item=>({value:item.id,label:item.name}))} onChange={value=>void load(value)} />} />
      <ItsmListTable fill queryKey={`${workflowId}:${keyword}`} rowKey="id" dataSource={variables.filter(item=>`${item.key} ${item.name}`.toLowerCase().includes(keyword.trim().toLowerCase()))} columns={[{title:t('itsm.admin.key'),dataIndex:'key',key:'key'},{title:t('itsm.portal.name'),dataIndex:'name',key:'name'}]} />
      <div className="flex flex-wrap gap-2">
        <Input className="w-40" aria-label={t('itsm.workflow.variablesPage.variableKey')} placeholder={t('itsm.workflow.variablesPage.variableKey')} value={keyName} onChange={(event) => setKeyName(event.target.value)} />
        <Input className="w-64" aria-label={t('itsm.workflow.variablesPage.sampleFormData')} placeholder={t('itsm.workflow.variablesPage.sampleFormData')} value={sample} onChange={(event) => setSample(event.target.value)} />
        <Button
          type="primary"
          onClick={() => {
            if (!workflowId || !keyName.trim()) {
              return;
            }
            const formData: Record<string, string> = {};
            sample.split(',').forEach((pair) => {
              const [field, value] = pair.split('=');
              if (field && value != null) {
                formData[field.trim()] = value.trim();
              }
            });
            void api.testVariable({ workflow_id: workflowId, key: keyName.trim(), form_data: formData }).then((data) => {
              const payload = data as { value?: unknown; source?: string };
              setResult(`${payload.source || ''} = ${String(payload.value ?? '')}`);
            }).catch((error: unknown) => showItsmError(error, t('itsm.workflow.variablesPage.testFailed'), message.error));
          }}
        >
          {t('itsm.workflow.variablesPage.test')}
        </Button>
      </div>
      {result ? <div className="text-sm">{result}</div> : null}
    </div>
  );
}
