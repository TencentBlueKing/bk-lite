'use client';

import { ItsmRowActions, ItsmListToolbar, ItsmCreateButton } from '@/app/itsm/components/list-controls';
import { showItsmError } from '@/app/itsm/components/error-feedback';

import { message } from 'antd';
import { ItsmModal as OperateModal } from '@/app/itsm/components/interaction-surfaces';
import { FieldRow } from '../../components/field-row';
import { useCallback, useEffect, useState } from 'react';
import CustomTable from '@/app/itsm/components/itsm-list-table';
import { useItsmApi } from '../../api/useItsmApi';
import { useTranslation } from '@/utils/i18n';
import { UserNames } from '../../components/user-names';
import { UserSelector } from '../../components/user-selector';

interface ProxyItem {
  id: number;
  principal: string;
  agent: string;
  is_enabled: boolean;
}

export default function Page() {
  const { t } = useTranslation();
  const api = useItsmApi();
  const [open,setOpen] = useState(false);
  const [keyword,setKeyword] = useState('');
  const [saving,setSaving] = useState(false);
  const [items, setItems] = useState<ProxyItem[]>([]);
  const [principal, setPrincipal] = useState<string[]>([]);
  const [agent, setAgent] = useState<string[]>([]);
  const [principalError, setPrincipalError] = useState('');
  const [agentError, setAgentError] = useState('');

  const load = useCallback(async () => {
    const data = await api.listResources('proxies') as { items?: ProxyItem[] };
    setItems(data.items || []);
  }, [api.listResources]);

  useEffect(() => {
    if (!api.ready) {
      return;
    }
    void load().catch((error: unknown) => showItsmError(error, t('itsm.ticket.loadFailed'), message.error));
  }, [api.ready, load]);

  return (
    <div className="flex h-full min-h-0 flex-col overflow-hidden rounded-md bg-[var(--color-bg)] p-4">
      <div className="flex min-h-0 flex-1 flex-col">
        <ItsmListToolbar search={{value:keyword,onChange:setKeyword,placeholder:t('itsm.admin.searchUser')}} actions={<ItsmCreateButton onClick={() => { setPrincipalError(''); setAgentError(''); setOpen(true); }} />} />
        <CustomTable fill queryKey={keyword}
          rowKey="id"
          dataSource={items.filter(item => `${item.principal} ${item.agent}`.toLowerCase().includes(keyword.trim().toLowerCase()))}
          locale={{ emptyText: t('itsm.admin.emptyProxy') }}
          columns={[
            { title: t('itsm.admin.principal'), dataIndex: 'principal', key: 'principal', render: (value: string) => <UserNames names={value ? [value] : []} /> },
            { title: t('itsm.admin.agent'), dataIndex: 'agent', key: 'agent', render: (value: string) => <UserNames names={value ? [value] : []} /> },
            { title: t('itsm.admin.state'), key: 'enabled', render: (_value: unknown, item: ProxyItem) => (item.is_enabled ? t('itsm.admin.enable') : t('itsm.admin.disable')) },
            { fixed: 'right' as const, width: 160,
              title: t('itsm.ticket.action'),
              key: 'actions',
              render: (_value: unknown, item: ProxyItem) => <ItsmRowActions items={[{key: 'action-0', label: item.is_enabled ? t('itsm.admin.disable') : t('itsm.admin.enable'), kind: 'publish' as const, onClick: () => {
                void api.updateResource('proxies', item.id, { is_enabled: !item.is_enabled }).then(load);
              }},
              {key: 'action-1', label: t('itsm.common.delete'), kind: 'delete' as const, danger: true, confirm: {title: t('itsm.admin.deleteProxy'), content: undefined }, onClick: () => { void api.deleteResource('proxies', item.id).then(load); }}]} />,
            },
          ]}
        />
      </div>
      <OperateModal formValue={{principal,agent}} title={t('itsm.settings.proxies.newProxy')} open={open} onCancel={() => setOpen(false)} confirmLoading={saving} onOk={async () => {
        const nextPrincipal = principal[0] ? '' : t('itsm.settings.proxies.choosePrincipal');
        const nextAgent = agent[0] ? '' : t('itsm.settings.proxies.chooseAgent');
        setPrincipalError(nextPrincipal);
        setAgentError(nextAgent);
        if (nextPrincipal || nextAgent) return;
        setSaving(true);
        try { await api.createResource('proxies',{principal:principal[0],agent:agent[0],is_enabled:true}); setOpen(false);setPrincipal([]);setAgent([]);await load(); } catch(error) { showItsmError(error, t('itsm.common.saveFailed'), message.error); } finally { setSaving(false); }
      }}><div className="flex flex-col gap-6"><FieldRow label={t('itsm.admin.principal')} required error={principalError}><UserSelector ariaLabel={t('itsm.admin.principal')} status={principalError ? 'error' : undefined} multiple={false} value={principal} onChange={value => { setPrincipal(value); setPrincipalError(''); }} /></FieldRow><FieldRow label={t('itsm.admin.agent')} required error={agentError}><UserSelector ariaLabel={t('itsm.admin.agent')} status={agentError ? 'error' : undefined} multiple={false} value={agent} onChange={value => { setAgent(value); setAgentError(''); }} /></FieldRow></div></OperateModal>
    </div>
  );
}
