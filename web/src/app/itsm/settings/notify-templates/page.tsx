'use client';

import { ItsmListEntry } from '@/app/itsm/components/list-entry';
import { showItsmError } from '@/app/itsm/components/error-feedback';

import { ItsmRowActions, ItsmListToolbar, ItsmCreateButton } from '@/app/itsm/components/list-controls';

import { Input, Select, Tag, message } from 'antd';
import { useCallback, useEffect, useState } from 'react';
import { ItsmModal as OperateModal } from '@/app/itsm/components/interaction-surfaces';
import CustomTable from '@/app/itsm/components/itsm-list-table';
import { useItsmApi } from '../../api/useItsmApi';
import { FieldRow } from '../../components/field-row';
import { useTranslation } from '@/utils/i18n';

interface TemplateItem {
  id: number;
  event: string;
  channel_type: 'site' | 'im';
  title_tpl: string;
  content_tpl: string;
  is_builtin: boolean;
}

export default function NotifyTemplatesPage() {
  const { t } = useTranslation();
  const api = useItsmApi();
  const [keyword, setKeyword] = useState('');
  const [items, setItems] = useState<TemplateItem[]>([]);
  const [canEdit, setCanEdit] = useState(false);
  const [saving, setSaving] = useState(false);
  const [open, setOpen] = useState(false);
  const [editing, setEditing] = useState<TemplateItem | null>(null);
  const [event, setEvent] = useState('');
  const [channel, setChannel] = useState<TemplateItem['channel_type']>('site');
  const [title, setTitle] = useState('');
  const [content, setContent] = useState('');
  const [eventError, setEventError] = useState('');
  const [titleError, setTitleError] = useState('');
  const channels = [
    { value: 'site' as const, label: t('itsm.settings.notifyTemplates.siteChannel') },
    { value: 'im' as const, label: t('itsm.settings.notifyTemplates.imChannel') },
  ];

  const load = useCallback(async () => {
    const data = await api.listNotifyTemplates() as { items?: TemplateItem[]; can_edit?: boolean };
    setItems(data.items || []);
    setCanEdit(data.can_edit === true);
  }, [api.listNotifyTemplates]);

  useEffect(() => {
    if (!api.ready) {
      return;
    }
    void load().catch((error: unknown) => showItsmError(error, t('itsm.ticket.loadFailed'), message.error));
  }, [api.ready, load]);

  const start = (item?: TemplateItem) => {
    setEditing(item || null);
    setEvent(item?.event || '');
    setChannel(item?.channel_type === 'im' ? 'im' : 'site');
    setTitle(item?.title_tpl || '');
    setContent(item?.content_tpl || '');
    setEventError('');
    setTitleError('');
    setOpen(true);
  };

  const save = async () => {
    const nextEvent = event.trim() ? '' : t('itsm.settings.notifyTemplates.eventRequired');
    const nextTitle = title.trim() ? '' : t('itsm.settings.notifyTemplates.titleRequired');
    setEventError(nextEvent);
    setTitleError(nextTitle);
    if (nextEvent || nextTitle) return;
    setSaving(true);
    try {
      await api.saveNotifyTemplate({ id: editing?.id, event: event.trim(), channel_type: channel, title_tpl: title.trim(), content_tpl: content });
      setOpen(false);
      message.success(editing ? t('itsm.portal.saved') : t('itsm.portal.created'));
      await load();
    } catch (error) {
      showItsmError(error, t('itsm.ticket.loadFailed'), message.error);
    } finally {
      setSaving(false);
    }
  };

  const remove = async (id: number) => {
    try {
      await api.deleteNotifyTemplate(id);
      await load();
    } catch (error) {
      showItsmError(error, t('itsm.ticket.loadFailed'), message.error);
    }
  };

  return (
    <div className="flex h-full min-h-0 flex-col overflow-hidden rounded-md bg-[var(--color-bg)] p-4">
      <div className="flex min-h-0 flex-1 flex-col">
        <ItsmListToolbar search={{ value: keyword, onChange: setKeyword, placeholder: t('itsm.admin.searchName') }} actions={canEdit && <ItsmCreateButton onClick={() => start()} />} />
        <CustomTable fill queryKey={keyword}
          rowKey="id"
          dataSource={items.filter(item => `${item.event} ${item.title_tpl}`.toLowerCase().includes(keyword.trim().toLowerCase()))}
          locale={{ emptyText: t('itsm.admin.emptyNotify') }}
          columns={[
            { title: t('itsm.admin.event'), dataIndex: 'event', key: 'event', render: (value: string) => <Tag bordered={false}>{value}</Tag> },
            { title: t('itsm.settings.notifyTemplates.channel'), dataIndex: 'channel_type', key: 'channel_type', render: (value: string) => channels.find(item => item.value === value)?.label || value },
            { title: t('itsm.admin.noticeTitle'), dataIndex: 'title_tpl', key: 'title_tpl', render: (value: string, item: TemplateItem) => canEdit ? <ItsmListEntry onClick={() => start(item)}>{value}</ItsmListEntry> : value },
            ...(canEdit ? [{ fixed: 'right' as const, width: 160,
              title: t('itsm.ticket.action'),
              key: 'actions',
              render: (_value: unknown, item: TemplateItem) => <ItsmRowActions items={[{key: 'action-0', label: t('itsm.common.edit'), kind: 'edit' as const, onClick: () => start(item)},
                ...(item.is_builtin ? [] : [{key: 'action-1', label: t('itsm.common.delete'), kind: 'delete' as const, danger: true, confirm: {title: t('itsm.admin.deleteNotify'), content: undefined }, onClick: () => void remove(item.id)}])]} />,
            }] : []),
          ]}
        />
      </div>
      <OperateModal formValue={{event,channel,title,content}} title={editing ? t('itsm.admin.editNotify') : t('itsm.admin.newNotify')} open={open} onCancel={() => setOpen(false)} confirmLoading={saving} onOk={save}>
        <div className="flex flex-col gap-6">
          <FieldRow label={t('itsm.admin.event')} required error={eventError}>
            <Input aria-label={t('itsm.admin.eventKey')} status={eventError ? 'error' : undefined} disabled={editing?.is_builtin} placeholder={t('itsm.admin.eventKey')} value={event} onChange={(input) => { setEvent(input.target.value); setEventError(''); }} />
          </FieldRow>
          <FieldRow label={t('itsm.settings.notifyTemplates.channel')}>
            <Select aria-label={t('itsm.settings.notifyTemplates.channel')} className="w-full" disabled={editing?.is_builtin} value={channel} options={channels} onChange={setChannel} />
          </FieldRow>
          <FieldRow label={t('itsm.admin.noticeTitle')} required error={titleError}>
            <Input aria-label={t('itsm.admin.noticeTitle')} status={titleError ? 'error' : undefined} placeholder={t('itsm.admin.titleTpl')} value={title} onChange={(input) => { setTitle(input.target.value); setTitleError(''); }} />
          </FieldRow>
          <FieldRow label={t('itsm.admin.content')} tip={t('itsm.settings.notifyTemplates.contentHint')}>
            <Input.TextArea aria-label={t('itsm.admin.content')} rows={4} placeholder={t('itsm.admin.contentTpl')} value={content} onChange={(input) => setContent(input.target.value)} />
          </FieldRow>
        </div>
      </OperateModal>
    </div>
  );
}
