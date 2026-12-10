'use client';

import { ItsmListEntry } from '@/app/itsm/components/list-entry';
import { showItsmError } from '@/app/itsm/components/error-feedback';

import { ItsmListToolbar, ItsmCreateButton, ItsmRowActions } from '@/app/itsm/components/list-controls';

import { Input, message } from 'antd';
import { ItsmModal as OperateModal } from '@/app/itsm/components/interaction-surfaces';
import { FieldRow } from '../components/field-row';
import { useRouter } from 'next/navigation';
import { useCallback, useEffect, useState } from 'react';
import CustomTable from '@/app/itsm/components/itsm-list-table';
import { useTranslation } from '@/utils/i18n';
import { useItsmApi } from '../api/useItsmApi';
import type { NamedItem } from '../types';

export default function FormListPage() {
  const { t } = useTranslation();
  const api = useItsmApi();
  const router = useRouter();
  const [items, setItems] = useState<NamedItem[]>([]);
  const [name, setName] = useState('');
  const [keyword, setKeyword] = useState('');
  const [createOpen, setCreateOpen] = useState(false);
  const [nameError, setNameError] = useState('');

  const load = useCallback(async () => {
    const data = await api.listForms() as { items?: NamedItem[] };
    setItems(data.items || []);
  }, [api.listForms]);

  useEffect(() => {
    if (!api.ready) {
      return;
    }
    void load().catch((error: unknown) => showItsmError(error, t('itsm.ticket.loadFailed'), message.error));
  }, [api.ready, load]);

  const create = async () => {
    if (!name.trim()) {
      setNameError(t('itsm.admin.needFormName'));
      return;
    }
    const created = await api.createForm({ name: name.trim(), key: `form_${Date.now()}` }) as { id: number };
    router.push(`/itsp/form/designer/${created.id}`);
  };

  return (
    <div className="flex h-full min-h-0 flex-col overflow-hidden rounded-md bg-[var(--color-bg)] p-4">
      <div className="flex min-h-0 flex-1 flex-col">
        <ItsmListToolbar search={{value: keyword, onChange: setKeyword, label: t('itsm.form.page.search'), placeholder: t('itsm.admin.searchName')}} actions={<>
<ItsmCreateButton onClick={() => { setNameError(''); setCreateOpen(true); }}>{t('itsm.admin.newForm')}</ItsmCreateButton>
</>} />
        <CustomTable fill queryKey={keyword}
          rowKey="id"
          dataSource={items.filter((item) => !keyword.trim() || `${item.name} ${item.key}`.toLowerCase().includes(keyword.trim().toLowerCase()))}
          locale={{ emptyText: t('itsm.admin.emptyForm') }}
          columns={[
            { title: t('itsm.portal.name'), dataIndex: 'name', key: 'name', render: (value: string, item: NamedItem) => <ItsmListEntry href={`/itsp/form/designer/${item.id}`}>{value}</ItsmListEntry> },
            { title: t('itsm.admin.key'), dataIndex: 'key', key: 'key' },
            {
              title: t('itsm.ticket.action'),
              key: 'action',
              fixed: 'right', width: 120,
              render: (_value, record: NamedItem) => <ItsmRowActions items={[
                {key: 'design', label: t('itsm.admin.designForm'), kind: 'edit', onClick: () => router.push(`/itsp/form/designer/${record.id}`)},
              ]} />,
            },
          ]}
        />
      </div>
      <OperateModal formValue={name} title={t('itsm.admin.newForm')} open={createOpen} onCancel={() => setCreateOpen(false)} onOk={create}>
        <FieldRow label={t('itsm.admin.formName')} required error={nameError}><Input aria-label={t('itsm.admin.formName')} status={nameError ? 'error' : undefined} value={name} onChange={event => { setName(event.target.value); setNameError(''); }} placeholder={t('itsm.admin.formName')} /></FieldRow>
      </OperateModal>
    </div>
  );
}
