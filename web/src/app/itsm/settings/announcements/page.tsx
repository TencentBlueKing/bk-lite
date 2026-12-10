'use client';

import { ItsmListEntry } from '@/app/itsm/components/list-entry';
import { showItsmError } from '@/app/itsm/components/error-feedback';

import { ItsmRowActions, ItsmListToolbar, ItsmListTabs, ItsmCreateButton } from '@/app/itsm/components/list-controls';

import { Button, Input, message } from 'antd';
import { useCallback, useEffect, useRef, useState } from 'react';
import { ItsmModal as OperateModal } from '@/app/itsm/components/interaction-surfaces';
import CustomTable from '@/app/itsm/components/itsm-list-table';
import { useItsmApi } from '../../api/useItsmApi';
import EllipsisWithTooltip from '@/components/ellipsis-with-tooltip';
import { FieldRow } from '../../components/field-row';
import { useTranslation } from '@/utils/i18n';

interface NoticeItem {
  id: number;
  title: string;
  content: string;
  is_enabled: boolean;
}

export default function Page() {
  const { t } = useTranslation();
  const api = useItsmApi();
  const [keyword, setKeyword] = useState('');
  const [status, setStatus] = useState('all');
  const [items, setItems] = useState<NoticeItem[]>([]);
  const [open, setOpen] = useState(false);
  const [editing, setEditing] = useState<NoticeItem | null>(null);
  const [title, setTitle] = useState('');
  const [content, setContent] = useState('');
  const editorRef = useRef<HTMLDivElement>(null);

  const load = useCallback(async () => {
    const data = await api.listResources('announcements') as { items?: NoticeItem[] };
    setItems(data.items || []);
  }, [api.listResources]);

  useEffect(() => {
    if (!api.ready) {
      return;
    }
    void load().catch((error: unknown) => showItsmError(error, t('itsm.ticket.loadFailed'), message.error));
  }, [api.ready, load]);

  const start = (item?: NoticeItem) => {
    setEditing(item || null);
    setTitle(item?.title || '');
    setContent(item?.content || '');
    setOpen(true);
    window.setTimeout(() => {
      if (editorRef.current) {
        editorRef.current.innerHTML = item?.content || '';
      }
    }, 0);
  };

  const save = async () => {
    const body = { title, content };
    if (editing) {
      await api.updateResource('announcements', editing.id, body);
    } else {
      await api.createResource('announcements', { ...body, is_enabled: true });
    }
    setOpen(false);
    message.success(editing ? t('itsm.portal.saved') : t('itsm.admin.publishedNotice'));
    await load();
  };

  return (
    <div className="flex h-full min-h-0 flex-col overflow-hidden rounded-md bg-[var(--color-bg)] p-4">
      <div className="flex min-h-0 flex-1 flex-col">
        <ItsmListToolbar leading={<ItsmListTabs activeKey={status} onChange={setStatus} items={[
          {key:'all',label:t('itsm.settings.announcements.all')}, {key:'enabled',label:t('itsm.admin.enable')}, {key:'disabled',label:t('itsm.admin.disable')},
        ]} />} search={{ value: keyword, onChange: setKeyword, placeholder: t('itsm.settings.announcements.searchTitle') }} actions={<ItsmCreateButton onClick={() => start()} />} />
        <CustomTable fill queryKey={`${status}:${keyword}`}
          rowKey="id"
          dataSource={items.filter(item => (status === 'all' || (status === 'enabled' ? item.is_enabled : !item.is_enabled)) && item.title.toLowerCase().includes(keyword.trim().toLowerCase()))}
          locale={{ emptyText: t('itsm.admin.emptyNotice') }}
          columns={[
            { title: t('itsm.admin.noticeTitle'), dataIndex: 'title', key: 'title', render: (value: string, item: NoticeItem) => <ItsmListEntry onClick={() => start(item)}>{value}</ItsmListEntry> },
            { title: t('itsm.admin.content'), dataIndex: 'content', key: 'content', render: (value: string) => <EllipsisWithTooltip className="w-full truncate" text={value || '--'} /> },
            { title: t('itsm.admin.state'), key: 'enabled', render: (_value: unknown, item: NoticeItem) => (item.is_enabled ? t('itsm.admin.enable') : t('itsm.admin.disable')) },
            { fixed: 'right' as const, width: 200,
              title: t('itsm.ticket.action'),
              key: 'actions',
              render: (_value: unknown, item: NoticeItem) => <ItsmRowActions items={[{key: 'action-0', label: t('itsm.common.edit'), kind: 'edit' as const, onClick: () => start(item)},
                {key: 'action-1', label: item.is_enabled ? t('itsm.admin.disable') : t('itsm.admin.enable'), kind: 'publish' as const, onClick: () => {
                  void api.updateResource('announcements', item.id, { is_enabled: !item.is_enabled }).then(load);
                }},
                {key: 'action-2', label: t('itsm.common.delete'), kind: 'delete' as const, danger: true, confirm: {title: t('itsm.admin.deleteNotice'), content: undefined }, onClick: () => { void api.deleteResource('announcements', item.id).then(load); }}]} />,
            },
          ]}
        />
      </div>
      <OperateModal formValue={{title,content}} title={editing ? t('itsm.admin.editNotice') : t('itsm.admin.newNotice')} open={open} onCancel={() => setOpen(false)} onOk={save}>
        <div className="flex flex-col gap-6">
          <FieldRow label={t('itsm.admin.noticeTitle')}>
            <Input placeholder={t('itsm.admin.noticeTitle')} value={title} onChange={(event) => setTitle(event.target.value)} />
          </FieldRow>
          <FieldRow label={t('itsm.admin.content')} align="start">
            <div className="flex flex-col gap-2">
              <div className="flex gap-2">
                <Button size="small" onClick={() => document.execCommand('bold')}>{t('itsm.admin.bold')}</Button>
                <Button size="small" onClick={() => {
                  const url = window.prompt(t('itsm.admin.imageUrl'));
                  if (url) {
                    document.execCommand('insertImage', false, url);
                  }
                }}>{t('itsm.admin.insertImage')}</Button>
              </div>
              <div
                ref={editorRef}
                className="min-h-32 rounded border border-[var(--color-border)] p-2 text-sm"
                contentEditable
                suppressContentEditableWarning
                onInput={(event) => setContent((event.target as HTMLDivElement).innerHTML)}
              />
            </div>
          </FieldRow>
        </div>
      </OperateModal>
    </div>
  );
}
