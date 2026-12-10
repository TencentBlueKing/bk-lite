'use client';

import { useEffect, useState } from 'react';
import { Input, Select, message as antdMessage } from 'antd';
import { useItsmApi } from '../api/useItsmApi';
import { FieldTip } from './field-row';
import type { IntegrationItem } from '../form/integrations/helpers';
import { parseInputs } from '../form/integrations/helpers';
import { useTranslation } from '@/utils/i18n';

export function IntegrationNodeSettings({ config, onChange }: { config: Record<string, unknown>; onChange: (config: Record<string, unknown>) => void }) {
  const { t } = useTranslation();
  const api = useItsmApi();
  const [message, contextHolder] = antdMessage.useMessage();
  const [items, setItems] = useState<IntegrationItem[]>([]);
  const [text, setText] = useState(JSON.stringify(config.inputs || {}, null, 2));
  const [error, setError] = useState('');
  useEffect(() => { if (api.ready) void api.listIntegrations(true).then(value => setItems((value as { items: IntegrationItem[] }).items)).catch(() => message.error(t('itsm.integrationNode.loadFailed'))); }, [api.ready, api.listIntegrations, message, t]);
  return <>
    {contextHolder}
    <Select aria-label={t('itsm.integrationNode.select')} placeholder={t('itsm.integrationNode.placeholder')} showSearch optionFilterProp="label" value={config.integration_id as number | undefined} options={items.filter(item => item.is_enabled && item.kind !== 'todo').map(item => ({ value: item.id, label: `${item.kind === 'api' ? 'API' : 'Python'} · ${item.name}` }))} onChange={integration_id => onChange({ ...config, integration_id })} />
    <div className="flex flex-col gap-2">
      <span className="inline-flex items-center text-sm leading-5 text-[var(--color-text-2)]">
        {t('itsm.integrationNode.inputs')}
        <FieldTip tip={t('itsm.integrationNode.inputsHint')} />
      </span>
      <Input.TextArea aria-label={t('itsm.integrationNode.inputs')} rows={7} value={text} status={error ? 'error' : undefined} onChange={event => { const value = event.target.value; setText(value); try { const inputs = parseInputs(value); setError(''); onChange({ ...config, inputs }); } catch { setError(t('itsm.integrationNode.invalidJson')); onChange({ ...config, inputs: null }); } }} />
      {error && <p role="alert" className="m-0 text-xs leading-5 text-[var(--color-fail)]">{error}</p>}
    </div>
    <Input aria-label={t('itsm.integrationNode.resultField')} placeholder={t('itsm.integrationNode.resultFieldHint')} value={String(config.result_field || '')} onChange={event => onChange({ ...config, result_field: event.target.value })} />
  </>;
}
