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

interface VipItem {
  id: number;
  username: string;
}

export default function Page() {
  const { t } = useTranslation();
  const api = useItsmApi();
  const [open,setOpen] = useState(false);
  const [keyword,setKeyword] = useState('');
  const [saving,setSaving] = useState(false);
  const [items, setItems] = useState<VipItem[]>([]);
  const [username, setUsername] = useState<string[]>([]);
  const [userError, setUserError] = useState('');

  const load = useCallback(async () => {
    const data = await api.listResources('vips') as { items?: VipItem[] };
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
        <ItsmListToolbar search={{value:keyword,onChange:setKeyword,placeholder:t('itsm.admin.searchUser')}} actions={<ItsmCreateButton onClick={() => { setUserError(''); setOpen(true); }} />} />
        <CustomTable fill queryKey={keyword}
          rowKey="id"
          dataSource={items.filter(item => `${item.username}`.toLowerCase().includes(keyword.trim().toLowerCase()))}
          locale={{ emptyText: t('itsm.admin.emptyVip') }}
          columns={[
            { title: t('itsm.admin.username'), dataIndex: 'username', key: 'username', render: (value: string) => <UserNames names={value ? [value] : []} /> },
            { fixed: 'right' as const, width: 120,
              title: t('itsm.ticket.action'),
              key: 'actions',
              render: (_value: unknown, item: VipItem) => <ItsmRowActions items={[{key: 'action-0', label: t('itsm.common.delete'), kind: 'delete' as const, danger: true, confirm: {title: t('itsm.admin.deleteUser'), content: undefined }, onClick: () => { void api.deleteResource('vips', item.id).then(load); }}]} />,
            },
          ]}
        />
      </div>
      <OperateModal formValue={username} title={t('itsm.settings.vips.newVip')} open={open} onCancel={() => setOpen(false)} confirmLoading={saving} onOk={async () => {
        if (!username[0]) { setUserError(t('itsm.settings.vips.chooseUser')); return; }
        setSaving(true);
        try { await api.createResource('vips',{username:username[0]}); setOpen(false);setUsername([]);await load(); } catch(error) { showItsmError(error, t('itsm.common.saveFailed'), message.error); } finally { setSaving(false); }
      }}><div className="flex flex-col gap-4"><FieldRow label={t('itsm.admin.username')} required error={userError}><UserSelector ariaLabel={t('itsm.admin.username')} status={userError ? 'error' : undefined} multiple={false} value={username} onChange={value => { setUsername(value); setUserError(''); }} /></FieldRow></div></OperateModal>
    </div>
  );
}
