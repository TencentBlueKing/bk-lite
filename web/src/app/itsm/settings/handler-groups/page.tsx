'use client';

import { ItsmListEntry } from '@/app/itsm/components/list-entry';
import { showItsmError } from '@/app/itsm/components/error-feedback';

import { ItsmRowActions, ItsmListToolbar, ItsmCreateButton } from '@/app/itsm/components/list-controls';

import { Input, Select, message } from 'antd';
import { useCallback, useEffect, useState } from 'react';
import { ItsmModal as OperateModal } from '@/app/itsm/components/interaction-surfaces';
import CustomTable from '@/app/itsm/components/itsm-list-table';
import { useItsmApi } from '../../api/useItsmApi';
import { useTranslation } from '@/utils/i18n';
import { UserNames } from '../../components/user-names';
import { UserSelector } from '../../components/user-selector';
import { FieldRow } from '../../components/field-row';

interface HandlerGroupItem {
  id: number;
  name: string;
  members: string[];
  leaders: string[];
}

export default function HandlerGroupsPage() {
  const { t } = useTranslation();
  const api = useItsmApi();
  const [items, setItems] = useState<HandlerGroupItem[]>([]);
  const [keyword, setKeyword] = useState('');
  const [open, setOpen] = useState(false);
  const [editing, setEditing] = useState<HandlerGroupItem | null>(null);
  const [name, setName] = useState('');
  const [members, setMembers] = useState<string[]>([]);
  const [leaders, setLeaders] = useState<string[]>([]);
  const [canEdit, setCanEdit] = useState(false);
  const [nameError, setNameError] = useState('');

  const load = useCallback(async () => {
    const data = await api.listHandlerGroups() as { items?: HandlerGroupItem[]; can_edit?: boolean };
    setItems(data.items || []);
    setCanEdit(data.can_edit === true);
  }, [api.listHandlerGroups]);

  useEffect(() => {
    if (!api.ready) {
      return;
    }
    void load().catch((error: unknown) => showItsmError(error, t('itsm.ticket.loadFailed'), message.error));
  }, [api.ready, load]);

  const start = (item?: HandlerGroupItem) => {
    setEditing(item || null);
    setName(item?.name || '');
    setMembers(item?.members || []);
    setLeaders(item?.leaders || []);
    setNameError('');
    setOpen(true);
  };

  const save = async () => {
    if (!canEdit) return;
    if (!name.trim()) {
      setNameError(t('itsm.admin.needGroup'));
      return;
    }
    await api.createHandlerGroup({ id: editing?.id, name: name.trim(), members, leaders });
    setOpen(false);
    message.success(editing ? t('itsm.portal.saved') : t('itsm.portal.created'));
    await load();
  };

  const shown = items.filter((item) => !keyword.trim() || item.name.includes(keyword.trim()));

  return (
    <div className="flex h-full min-h-0 flex-col overflow-hidden rounded-md bg-[var(--color-bg)] p-4">
      <div className="flex min-h-0 flex-1 flex-col">
        <ItsmListToolbar search={{ value: keyword, onChange: setKeyword, placeholder: t('itsm.admin.searchGroup') }} actions={canEdit && <ItsmCreateButton onClick={() => start()} />} />
        <CustomTable fill queryKey={keyword}
          rowKey="id"
          dataSource={shown}
          locale={{ emptyText: t('itsm.admin.emptyGroup') }}
          columns={[
            { title: t('itsm.portal.name'), dataIndex: 'name', key: 'name', render: (value: string, item: HandlerGroupItem) => canEdit ? <ItsmListEntry onClick={() => start(item)}>{value}</ItsmListEntry> : value },
            { title: t('itsm.admin.leader'), dataIndex: 'leaders', key: 'leaders', render: (value: string[]) => <UserNames names={value || []} /> },
            { title: t('itsm.admin.members'), dataIndex: 'members', key: 'members', render: (value: string[]) => <UserNames names={value || []} /> },
            ...(canEdit ? [{ fixed: 'right' as const, width: 160,
              title: t('itsm.ticket.action'),
              key: 'actions',
              render: (_value: unknown, item: HandlerGroupItem) => <ItsmRowActions items={[{key: 'action-0', label: t('itsm.common.edit'), kind: 'edit' as const, onClick: () => start(item)},
                {key: 'action-1', label: t('itsm.common.delete'), kind: 'delete' as const, danger: true, confirm: {title: t('itsm.admin.deleteGroup'), content: undefined }, onClick: () => { void api.deleteHandlerGroup(item.id).then(load); }}]} />,
            }] : []),
          ]}
        />
      </div>
      <OperateModal formValue={{ name, members, leaders }} title={editing ? t('itsm.admin.editGroup') : t('itsm.admin.newGroup')} open={open} onCancel={() => setOpen(false)} onOk={save}>
        <div className="flex flex-col gap-6">
          <FieldRow label={t('itsm.portal.name')} required error={nameError}>
            <Input status={nameError ? 'error' : undefined} placeholder={t('itsm.admin.groupName')} value={name} onChange={(event) => { setName(event.target.value); setNameError(''); }} />
          </FieldRow>
          <FieldRow label={t('itsm.admin.members')}>
            <UserSelector ariaLabel={t('itsm.admin.members')} value={members} onChange={next => {
              setMembers(next);
              setLeaders(current => current.filter(leader => next.includes(leader)));
            }} />
          </FieldRow>
          <FieldRow label={t('itsm.admin.leader')}>
            <Select aria-label={t('itsm.admin.leader')} mode="multiple" className="w-full" value={leaders}
              placeholder={t('itsm.settings.handlerGroups.chooseLeader')} options={members.map(member => ({ value: member, label: member }))}
              onChange={setLeaders} />
          </FieldRow>
        </div>
      </OperateModal>
    </div>
  );
}
